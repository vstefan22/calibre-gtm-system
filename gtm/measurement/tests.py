from datetime import datetime,timedelta
from django.test import TestCase
from rest_framework.exceptions import ValidationError
from gtm.crm.models import Deal
from gtm.models import Company
from .events import History,ZONE,END,staffed
from .capture import ingest
from .models import Fact
from .registry import GATES,COMMON

AT=datetime(2027,2,4,12,tzinfo=ZONE)


class EvidenceTests(TestCase):
    def setUp(self):
        self.company=Company.objects.create(identity_key='synthetic',name='Test.invalid',domain='test.invalid')
        self.deal=Deal.objects.create(company=self.company,company_label=self.company.name,stage='Discovery')

    def row(self,kind='signature',ref='A',**extra):
        return dict(kind=kind,external=ref,reference=ref,occurred=AT.isoformat(),company=str(self.company.pk),evidence='Reserved simulator',**extra)

    def sign(self,style='blueprint',ref='A',amount=3000,**extra):
        return self.row(ref=ref,amount=amount,data=dict(binding=True,type=style),**extra)

    def save(self,*rows):
        return ingest(list(rows),'preview',END)

    def test_binding_and_replay(self):
        self.save(self.sign())
        self.assertTrue(self.save(self.sign())[0]['replay'])
        for k in ('nda','free','nonbinding'):
            with self.assertRaises(ValidationError):
                self.save(self.sign(k,'B'))
        with self.assertRaises(ValidationError):
            self.save(self.sign('pilot','B',0))
        self.save(self.sign('implementation','B',50000))
        h=History(AT)
        self.assertEqual(len(h.wins),1)
        self.assertEqual(len(h.builds),1)
        self.assertEqual(len(Fact.objects.all()),2)

    def test_qualification(self):
        gates=dict.fromkeys(COMMON+GATES['fit'],'pass')
        row=self.row('assessment',deal=str(self.deal.pk),offer='fit',data=dict(gates=gates,spend=35000,recurring=5000))
        self.save(row)
        self.deal.refresh_from_db()
        self.assertIsNone(self.deal.qualified_date)
        row.update(revision=2,reason='Invoice')
        row['data'].update(spend=50000,recurring=15000,fee=50000,months=0,extras=0)
        result=self.save(row)[0]['assessment']
        self.assertEqual((result['savings'],result['break_even']),(55000,17.1))
        self.assertEqual(len(History(AT).index['qualified']),1)

    def test_atomic_and_sla(self):
        with self.assertRaises(ValidationError):
            self.save(self.sign(),self.row('payment','B',amount=4000))
        self.assertFalse(Fact.objects.exists())
        self.assertEqual(staffed(datetime(2027,3,26,16,30,tzinfo=ZONE),{}),datetime(2027,3,29,9,30,tzinfo=ZONE))
        original=self.row('inquiry')
        self.save(original,{**original,'external':'B'})
        self.assertEqual(len(History(AT).open),1)
        self.save({**original,'kind':'response','external':'C','occurred':(AT+timedelta(hours=2)).isoformat(),'data':{'human':True}})
        self.assertFalse(History(END).open)

    def test_register(self):
        from .metrics import Report,RULES
        from .stats import wilson,required
        report=Report(History(AT))
        for code in RULES:
            self.assertEqual(report.metric(code)['id'],code)
        self.assertEqual(required(0,.001,.9),2302)
        self.assertEqual([round(x,1) for x in wilson(9,30)],[16.7,47.9])
        self.assertEqual(report.plan['day'],24)

    def test_financial(self):
        from .metrics import Report
        self.save(self.sign(),self.sign('implementation','B',50000),self.row('credit','C',amount=3000,data={'parent':'B','prepaid':'A'}),
            self.row('installment','D',amount=3000,due=AT.isoformat(),data={'parent':'A'}),
            self.row('payment','E',amount=3000,data={'parent':'D'}))
        report=Report(History(AT))
        self.assertEqual(report.ledger.summary['booked'],50000)
        self.assertEqual(report.metric('V4')['value'],100)
        self.assertEqual(report.metric('P5')['value'],100)
        self.assertEqual(report.plan['signatures'],1)
        self.assertEqual(report.metric('F7')['bottom'],0)
