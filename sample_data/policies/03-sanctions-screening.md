# Sanctions Screening Policy (fictional demonstration policy)

This is a fictional KYC policy written for demonstration. It is not a real
bank policy, and the sanctions list used by this system is fictional.

## Screening scope

Screen the company name, every beneficial owner, and every director against
the sanctions list on every case. Screening must run even when documents
look complete and the registry match is clean.

## Sanctions hit handling

A sanctions screening hit is a high risk factor. Escalate the case to a
human reviewer immediately, do not approve, and record the matched name,
the list name, and the screening evidence in the audit log. A confirmed
sanctions hit normally leads to rejection. Never override a sanctions hit
without documented senior approval.
