"""One PostgreSQL snapshot for each bounded batch. Resolve positive matches in detail."""

import json

from django.db import connection


def matches(scope, entries):
    with connection.cursor() as cursor:
        cursor.execute(
            r"""
            SELECT r.id,
              EXISTS(SELECT FROM gtm_suppression WHERE scope='company' AND key=ANY(r.suppression))
              OR EXISTS(SELECT FROM saas_candidateidentity WHERE scope=%s AND key=ANY(r.identities))
              OR EXISTS(SELECT FROM gtm_companyalias WHERE key=ANY(r.aliases))
              OR EXISTS(SELECT FROM gtm_company WHERE identity_key=ANY(r.aliases)
                  OR lower(domain)=ANY(r.domains)),
              EXISTS(SELECT FROM crm_prospect WHERE
                  lower(regexp_replace(website, '^(https?://)?(www\.)?([^:/?#]+).*$', '\3','i'))
                  =ANY(r.domains)),
              EXISTS(SELECT FROM crm_prospect WHERE company_id IS NULL AND website=''
                  AND lower(unresolved_company_name)=lower(r.name)),
              EXISTS(SELECT FROM saas_offerroute o JOIN saas_technologycheck t ON t.id=o.verification_id
                  WHERE t.scope=%s AND (t.domain=r.domain OR t.organization_id=r.org)
                  AND o.state <> 'closed')
            FROM jsonb_to_recordset(%s) r(id uuid, domain text, org text, name text,
                domains text[], identities text[], aliases text[], suppression text[])
        """,
            [scope, scope, json.dumps(entries)],
        )
        return {pk: flags for pk, *flags in cursor.fetchall()}
