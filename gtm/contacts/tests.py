from datetime import timedelta
from django.test import TestCase,SimpleTestCase
from django.contrib.auth import get_user_model
from django.utils.timezone import now
from gtm.models import Enrollment,Suppression,OfferAssignment
from gtm.intake import import_batch
from gtm.crm.models import Prospect
from gtm.planning import schedule
from gtm.fixtures import row
from .models import Discovery,Operation,SimulatedPerson,Settings,Event
from .services import drain
from . import rules

class CommercialRules(SimpleTestCase):
    def test_relevance(self):
        for offer,role,ctx in [('drupal','Executive Director',{'structure':'nonprofit'}),('rescue','CTO',{'problem':'crash'}),('prebuilt','Head of Delivery',{'function':'client delivery'}),('fit','CMO',{'function':'marketing'})]:
            with self.subTest(role=role):
                self.assertIsNotNone(rules.assess(offer,role,ctx,{},rules.defaults(offer),1))
        for role in ['Salesforce Administrator','Intern','Assistant to CEO']:
            self.assertIsNone(rules.assess('fit',role,{}, {},rules.defaults('fit'),1))

class DiscoveryTests(TestCase):
    def setUp(self):
        self.at=now()
        import_batch([row("tools",roster_size=0)],self.at,'new')
        self.job=Discovery.objects.get()
        self.client.force_login(get_user_model().objects.create_user(username='preview'))

    def person(self,key,role,**attrs):
        name='Test '+key
        proof=dict(employer='tools.example',name=name,title=role,excerpt=f'{name} is {role}',source='https://tools.example/team',confidence='confirmed',**attrs.pop('proof',{}))
        return SimulatedPerson.objects.create(domain='tools.example',person='sim-'+key,title=role,name=name,observed=self.at,evidence=proof,zone='America/New_York',email=attrs.pop('email',key+'@tools.example'),**attrs)

    def work(self):
        drain(self.at)
        self.job.refresh_from_db()
        self.assertNotEqual(self.job.state,'failed',self.job.reason)

    def test_ready_single_no_release(self):
        self.person('finance','CFO')
        self.work()
        self.assertTrue(self.job.ready)
        self.assertEqual(Prospect.objects.get().email,'finance@tools.example')
        schedule(self.at)
        self.assertFalse(Enrollment.objects.exists())
        self.assertEqual(Event.objects.filter(kind='ready').count(),1)

    def test_progressive_availability_and_complement(self):
        self.person('fin','CFO',email='')
        self.person('ops','COO')
        self.person('tech','IT Director')
        self.person('fin2','Finance Director')
        self.work()
        self.assertEqual(self.job.buyers.get(position=1).person.title,'CFO')
        self.assertEqual(self.job.active.email,'ops@tools.example')
        self.assertEqual(self.job.buyers.get(position=3).person.title,'IT Director')
        self.assertEqual(Operation.objects.count(),2)
        self.job.due=self.at
        self.job.save()
        self.work()
        self.assertEqual(Operation.objects.count(),2)

    def test_override(self):
        self.person('fin','CFO')
        self.person('ops','COO',proof={'procurement':True})
        self.work()
        self.assertEqual(self.job.active.email,'ops@tools.example')
        self.assertTrue(self.job.buyers.get(position=1).decision['override'])
        self.assertEqual(Operation.objects.count(),1)

    def test_block_before_spend(self):
        self.person('fin','CFO')
        Suppression.objects.create(scope='company',key='tools',reason='stop')
        self.work()
        self.assertFalse(Operation.objects.exists())
        self.assertFalse(self.job.ready)

    def test_phone_only_and_reuse(self):
        self.person('ops','COO',email='',phone='+12025550102',response='pending')
        self.job.workflow='call_only'
        self.job.save()
        self.work()
        self.assertEqual(self.job.state,'pending')
        SimulatedPerson.objects.update(response='ok')
        self.at+=timedelta(minutes=2)
        self.work()
        self.assertTrue(self.job.ready)
        Settings.objects.update(call_target=120)
        self.job.due=self.at
        self.job.save()
        self.work()
        self.assertEqual(Operation.objects.get().consumed,9)

    def test_non_us(self):
        self.person('ops','COO',phone='+12025550102')
        company=OfferAssignment.objects.get().company
        company.country='GB'
        company.save()
        self.job.workflow='call_only'
        self.job.save()
        self.work()
        self.assertFalse(self.job.ready)
        self.assertFalse(Operation.objects.exists())

    def test_budget(self):
        self.person('finance','CFO')
        Settings.objects.create(pk=1,email_daily=0)
        self.work()
        self.assertEqual(self.job.state,'budget')
        self.assertFalse(Operation.objects.exists())

    def test_conflicting_or_old_verification(self):
        self.person('fin','CFO',proof={'contradicted':True})
        self.person('ops','COO',proof={'historical':True})
        self.person('junior','Administrator')
        self.work()
        self.assertFalse(Operation.objects.exists())
        self.assertFalse(self.job.ready)

    def test_manual_data_preserved(self):
        Prospect.objects.update(contact_name='Manually entered')
        self.person('ops','COO')
        self.work()
        self.assertEqual(self.job.state,'review')
        self.assertEqual(Prospect.objects.get().contact_name,'Manually entered')
