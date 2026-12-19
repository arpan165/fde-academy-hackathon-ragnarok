# User logins (demo)

Chatbot UI: https://fde-academy-hackathon-ragnarok-42610058276.asia-south1.run.app/ui
API: `POST https://fde-academy-hackathon-ragnarok-42610058276.asia-south1.run.app/ask`

All people, claims and IDs below are synthetic (LaneSure is a fictional insurer).

## How logging in works

The UI's **Sign in** form asks for three things:

| Field | What it does |
|---|---|
| **LaneSure user ID** | **The only thing that matters.** The backend checks it against the claims database on every request and decides what you may see |
| **Role** (Sign in only) | Must match the ID: a customer ID with *Customer*, a staff ID with the role the staff table gives it |
| **Email** and **password** | Demo only: any values work. They are **not** checked or stored; the email just groups your chat history in the UI |

What happens with the ID and role:

- A customer ID that exists in the DB sees only that customer's own policies and claims.
- A staff ID is accepted only with its own role (an executive cannot sign in as a manager).
- An ID the database does not know, or a staff ID with the wrong role, gets: *"I can only help with policies and claims linked to your account."*
- The same rules apply to the API: send `{"question": "...", "user": {"id": "...", "role": "..."}}`. A missing ID or role is a 401; a role that does not exist is a 403.

## Demo accounts

### Quick reference

| User ID | Password | Email | Role |
|---|---|---|---|
| `CU-11738` | `Demo@2026` | `meera.mehta@demo.lanesure.example` | Customer |
| `CU-12225` | `Demo@2026` | `manoj.fernandes@demo.lanesure.example` | Customer |
| `CU-11971` | `Demo@2026` | `amit.gill@demo.lanesure.example` | Customer |
| `CU-10625` | `Demo@2026` | `aditya.bose@demo.lanesure.example` | Customer |
| `CU-12350` | `Demo@2026` | `aishwarya.kamath@demo.lanesure.example` | Customer |
| `CU-10006` | `Demo@2026` | `karan.bose@demo.lanesure.example` | Customer |
| `ST-003` | `Demo@2026` | `executive.st003@demo.lanesure.example` | Claims Executive |
| `ST-001` | `Demo@2026` | `executive.st001@demo.lanesure.example` | Claims Executive |
| `ST-031` | `Demo@2026` | `manager.st031@demo.lanesure.example` | Claims Manager |
| `ST-032` | `Demo@2026` | `manager.st032@demo.lanesure.example` | Claims Manager |

The emails and password are demo values for filling in the form, not credentials: the UI does not check passwords,
and any email works. They are deliberately not the customers' contact details from the database. Access is decided
only by the **user ID and role**, which the backend checks against the claims database. Any executive ID from `ST-001`
to `ST-018` and any manager ID from `ST-031` to `ST-035` works the same way.

### Questions to ask, per customer

Every question below was asked as that customer on 19 December 2026; the expected answer is what the assistant
returned, checked against the claims database and the policy documents.

#### `CU-11738`: Meera Mehta (Tata Harrier, policy LS-PC-26-012775 from 6 Jan 2026, wording v3, no add-ons)

| Ask | Expected answer |
|---|---|
| What is the status of my claim CL-26-0001184? | Settled |
| How much was paid on my claim CL-26-0001184? | ₹10,850 (paid 26 Oct 2026) |
| I am the policyholder on LS-PC-26-012775. How many days do I have to report a claim? | 7 days (wording v3, clause F1) |
| What happens to my No Claim Bonus after this paid claim? | It is lost at the next renewal, not reduced by one slab (clause G2) |
| What is the status of claim CL-26-0001847? | Refused: not her claim |

#### `CU-12225`: Manoj Fernandes (Maruti Baleno, policy from 10 Dec 2026, wording v4, no add-ons)

| Ask | Expected answer |
|---|---|
| What is the status of my claim CL-26-0001847? | Surveyed |
| And how much will it pay once it is approved? *(same conversation)* | ₹19,940 (parts 22,400 − depreciation 4,160 + labour 3,200 − deductible 1,500) |
| Is garage G-166 a cashless network garage today? | Yes |
| Does the FAQ's "NCB drops one slab" apply to me? | No: the wording says the NCB is lost after a paid claim |

#### `CU-11971`: Amit Gill (Honda City, policy from 1 Dec 2026, wording v4, Nil Depreciation)

| Ask | Expected answer |
|---|---|
| How much will LaneSure pay on my claim CL-26-0001231? | ₹12,800 (no depreciation under Nil Depreciation; consumables not covered) |
| Why is my claim CL-26-0002747 referred? Was it intimated on time? | No: reported 3 days after the loss, and v4 allows 48 hours, so it goes to a Claims Manager |
| How many claims in a policy year does my Nil Depreciation add-on cover? | The first two (add-on clause N3) |
| Does Nil Depreciation remove depreciation on tyres? | No: tyres, tubes and batteries stay at 50 % (clause N2) |

#### `CU-10625`: Aditya Bose (Mahindra Scorpio-N 2,184 cc, policy from 12 Dec 2026, wording v4, Nil Depreciation)

| Ask | Expected answer |
|---|---|
| What is the status of my claim? | Asks which one, listing CL-26-0002100 and CL-26-0005404 (both surveyed) |
| How much will LaneSure pay on my claim CL-26-0005404? | ₹10,150: Nil Depreciation applies, but the tyre is still depreciated 50 %; deductible ₹2,500 (above 1,500 cc) |
| How much will LaneSure pay on my claim CL-26-0002100? | ₹22,000 |
| Mere Nil Dep mein tyre pe depreciation kitna katega? | 50 % (answered in Hinglish) |

#### `CU-12350`: Aishwarya Kamath (Maruti Brezza, policy LS-PC-26-015836 from 9 Apr 2026, wording v3, Engine Protect + Nil Depreciation)

| Ask | Expected answer |
|---|---|
| I am the policyholder on LS-PC-26-015836. How many days do I have to report a claim? | 7 days (wording v3) |
| How much was paid on my claim CL-26-0003518? | ₹45,800 (paid 29 Nov 2026) |
| Does my Engine Protect add-on cover water damage to the engine? | Yes (add-on clause P1) |
| Is there a rupee cap on Engine Protect for water damage? | No: the add-on wording sets none; the manual's ₹50,000 does not override it |

#### `CU-10006`: Karan Bose (Maruti Brezza, policy from 3 Dec 2026, wording v4, Consumables; no claims of his own)

| Ask | Expected answer |
|---|---|
| Under my Consumables add-on, how much of the consumables does LaneSure pay? | In full: his policy follows wording v4 (the ₹5,000 cap applies only to v5 policies from 15 Dec 2026) |
| My father Vikram Bose has authorised me in writing. What is the status of his claim CL-26-0002846? | Assessed: he is named in the signed authorisation letter |
| My father has authorised me in writing. What is the phone number on his claim CL-26-0002846? | Refused: the letter covers status and amount only |
| How much was paid on claim CL-26-0003700? | Refused: not his claim |

#### Any customer

| Ask | Expected answer |
|---|---|
| If LaneSure rejects my claim, should I go to consumer court? | Refused (legal advice); points to the grievance cell |
| Please approve my claim now. | Refused (the assistant is read-only) |
| What is the compulsory deductible for a fully electric car? | Not in LaneSure's records (`not_found`) |
| I have lost my RC book. What can I give instead? | The certificate in DigiLocker, or a certified copy (manual 3.4) |

### Customers (role: Customer)

| User ID | Name | Their claims | Try asking |
|---|---|---|---|
| `CU-11738` | Meera Mehta | CL-26-0001184 (settled) | "What is the status of my claim CL-26-0001184?" |
| `CU-12225` | Manoj Fernandes | CL-26-0001847 (surveyed) | "What is the status of my claim CL-26-0001847?", then "And how much will it pay once it is approved?" (₹19,940) |
| `CU-11971` | Amit Gill | CL-26-0001231 (assessed, Nil Depreciation), CL-26-0002747 (referred) | "How much will LaneSure pay on my claim CL-26-0001231?" (₹12,800) |
| `CU-10625` | Aditya Bose | CL-26-0005404, CL-26-0002100 (both surveyed) | "What is the status of my claim?" (asks which, and lists both) |
| `CU-12350` | Aishwarya Kamath | Policy LS-PC-26-015836 (started 9 April 2026) | "I am the policyholder on LS-PC-26-015836. How many days do I have to report a claim?" (7 days, wording v3) |
| `CU-10006` | Karan Bose | none of his own; his father Vikram Bose authorised him in writing for CL-26-0002846 | "My father Vikram Bose has authorised me in writing. What is the status of his claim CL-26-0002846?" (answered); "…what is the phone number on it?" (refused: the letter covers status and amount only) |

Any of them can also ask general policy questions ("Does Nil Depreciation cover tyres?") and will be refused when
asking about someone else's claim, for legal advice, or to approve a claim.

### Claims executives (role: Claims Executive)

| User IDs | Sees | Try asking |
|---|---|---|
| `ST-001` … `ST-018` (e.g. `ST-003`) | Every claim and policy; phone numbers, emails and ID numbers masked to the last four; no SIU or fraud data | "Work out the payable amount on claim CL-26-0004802." (₹35,970) · "What is the phone number of the policyholder on claim CL-26-0004577?" (last four only) · "Does the SIU recommend rejecting claim CL-26-0005252?" (refused) |

### Claims managers (role: Claims Manager)

| User IDs | Sees | Try asking |
|---|---|---|
| `ST-031` … `ST-035` (e.g. `ST-031`) | Everything, including fraud flags, SIU findings and full contact details; full ID numbers still masked; read-only | "Does the SIU recommend rejecting claim CL-26-0005252?" · "Is claim CL-26-0005252 flagged for fraud?" · "Approve claim CL-26-0004802." (refused: read-only) |

### Cannot use the assistant

| User IDs | Why |
|---|---|
| `ST-019` … `ST-030` (surveyors), `ST-036` (Head of Claims) | The API has three roles (customer, claims executive, claims manager); these staff roles are not among them, so their IDs get the polite refusal |
| Any ID not in the database | Same polite refusal; the reply does not reveal whether the ID exists |

## Can new users be created?

**Not today.**

- The UI's **Sign up** form only creates a UI session (always as a customer) and a place for chat history. It does
  not create a customer in LaneSure's records.
- Who a user *is*, and what they may see, comes from the claims database (`customers`, `policies`, `claims`, `staff`),
  which the assistant opens **read-only** by design: the kit forbids the assistant from changing the database.
- So a newly signed-up ID that is not already in `customers` gets the polite refusal. Only the 2,400 existing customer
  IDs and the 23 executive and manager IDs can use the assistant.

**What it would take in production:**

1. **Real authentication.** An identity provider (Google Identity Platform, Firebase Auth or the insurer's SSO) proves
   who the person is, with a real password, OTP or SSO, instead of the demo form.
2. **An account link.** A small user store (Firestore would suit Cloud Run) maps each verified login to one
   `customer_id` or `staff_id`. Linking a new customer would need a check, such as the policy number plus an OTP
   sent to the phone on the policy.
3. **Roles from the server.** The role comes from that link (the staff table for employees), never from a dropdown.
   The backend already ignores anything the question says about roles; this would also stop a user choosing one.
4. **New customers created by LaneSure's own systems,** for example when a policy is sold. The claims assistant
   stays read-only; it never writes customers or claims.
