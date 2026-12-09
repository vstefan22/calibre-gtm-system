from django.utils import timezone

from .models import Prospect


def register_company_lead(company, entered_at):
    """Represent a canonical intake company once, inside the intake transaction."""
    prospects = Prospect.objects.filter(company=company).order_by("created_at", "pk")
    if prospects.filter(from_company_intake=True).exists():
        return
    slot = company.roster.filter(ended_at__isnull=True).select_related("contact").order_by("rank").first()
    prospect = prospects.filter(contact_id=slot.contact_id).first() if slot else None
    prospect = prospect or prospects.first()
    day = timezone.localtime(entered_at).date()
    if prospect:
        prospect.from_company_intake = True
        prospect.date_added = prospect.date_added or day
        prospect.save(update_fields=["from_company_intake", "date_added"])
        return
    buyer = slot.contact if slot else None
    Prospect.objects.create(
        company=company, contact=buyer, from_company_intake=True, company_label=company.name,
        website=f"https://{company.domain}" if company.domain else "", country=company.country,
        status="New", date_added=day, contact_name=buyer.name if buyer else "",
        email=buyer.email if buyer else "", buyer_role=slot.role if slot else "",
        buyer_zone=buyer.timezone if buyer else "",
    )
