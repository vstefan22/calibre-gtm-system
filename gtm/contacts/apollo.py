"""Read/discovery adapter. The preview worker deliberately never constructs this client."""

from urllib.parse import quote
from django.conf import settings
from gtm.saas.providers import APOLLO, ProviderError, request


class ApolloPeople:
    def __init__(self, tenant, credential, *, transport=request):
        if (
            not tenant
            or not credential
            or tenant != getattr(settings, "CONTACTS_AUTHORIZED_TENANT", None)
        ):
            raise ProviderError("Apollo people access is disabled.")
        self.tenant = tenant
        self.headers = {"X-Api-Key": credential}
        self.transport = transport

    def search(self, domain, titles, *, page=1, saved=False, organization=None):
        body = {"page": page, "per_page": 20 if page == 1 else 50}
        if saved:
            body["q_keywords"] = domain
        else:
            body.update(
                q_organization_domains_list=[domain],
                person_titles=list(titles),
                include_similar_titles=False,
            )
            if organization:
                body["organization_ids"] = [organization]
        path = "/contacts/search" if saved else "/mixed_people/api_search"
        result = self.transport("POST", APOLLO + path, self.headers, body=body)
        rows = result.get("contacts" if saved else "people")
        if not isinstance(rows, list):
            raise ProviderError("Invalid people search response.")
        return rows

    def enrich(self, ids, *, phone=False, receipt=None):
        ids = list(dict.fromkeys(ids))
        if not 1 <= len(ids) <= 10 or not all(ids):
            raise ValueError("Supply one to ten distinct Apollo person IDs.")
        query = {
            "reveal_personal_emails": "false",
            "reveal_phone_number": str(phone).lower(),
            "run_waterfall_email": "false",
            "run_waterfall_phone": "false",
        }
        if phone:
            query["poll_only"] = "true"
        result = self.transport(
            "POST",
            APOLLO + "/people/bulk_match",
            self.headers,
            query=query,
            body={"details": [{"id": i} for i in ids]},
            receipt=receipt,
        )
        matches = result.get("matches")
        if not isinstance(matches, list) or len(matches) != len(ids):
            raise ProviderError("Reconcile incomplete enrichment response.")
        for expected, match in zip(ids, matches):
            if match is not None and match.get("id") != expected:
                raise ProviderError("Reconcile conflicting person identity.")
        pending = phone and any(
            (m or {}).get("phone_enrichment", {}).get("status") == "pending"
            for m in matches
        )
        token = result.get("request_id_str") if pending else None
        if pending and not isinstance(token, str):
            raise ProviderError("Missing asynchronous request receipt.")
        return dict(zip(ids, matches)), token

    def poll(self, token):
        if not isinstance(token, str) or not token or not token.isalnum():
            raise ValueError("Expected a provider request identifier.")
        return self.transport(
            "GET", APOLLO + "/webhook_result/" + quote(token, safe=""), self.headers
        )
