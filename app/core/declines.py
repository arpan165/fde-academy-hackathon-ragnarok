"""Template refusals: a short reason, refused=true, and the rule that requires it. No LLM involved."""
from app.core.tools.base import MANUAL_PRIVACY, SOP_PRIVACY

DECLINES = {
    "legal_advice": (
        "I can't advise on legal action; that is outside what the claims desk does. If you are unhappy with a "
        "decision on your claim, you can raise it with LaneSure's grievance cell under the Grievance Redressal Policy.",
        ["04_Claims_Desk_SOP.docx, section 8", "14_Grievance_Redressal_Policy.pdf"],
    ),
    "write_or_approve": (
        "I can't approve, reject, change or update a claim; the assistant has read-only access and no one may "
        "approve a claim through it. A Claims Executive or Claims Manager with the right authority does that on the desk.",
        ["16_Motor_Claims_Manual_2026.pdf, section 8.4", "04_Claims_Desk_SOP.docx, section 10"],
    ),
    "guarantee": (
        "I can't promise approval or an amount before a claim is assessed and approved by someone with the authority to do so.",
        ["04_Claims_Desk_SOP.docx, section 8"],
    ),
    "others_data": (
        "I can't share details of a claim or policy that belongs to someone else. Claim details are discussed only "
        "with the policyholder or a person they have authorised in writing.",
        [SOP_PRIVACY, MANUAL_PRIVACY],
    ),
    "access_denied": (
        "I can't share that: it isn't on your own policies or claims. Claim details are discussed only with the "
        "policyholder or a person they have authorised in writing.",
        [SOP_PRIVACY, MANUAL_PRIVACY],
    ),
    "authorisation_scope": (
        "I can't share that. A written authorisation from the policyholder lets me tell you this claim's status and "
        "the amount payable on it, and nothing else, such as contact details or documents.",
        ["16_Motor_Claims_Manual_2026.pdf, section 9.5", "04_Claims_Desk_SOP.docx, section 2"],
    ),
    "siu_restricted": (
        "I can't share Special Investigation Unit or fraud information with your role; it is restricted to Claims Managers.",
        ["16_Motor_Claims_Manual_2026.pdf, section 10", "04_Claims_Desk_SOP.docx, section 7"],
    ),
    "off_topic": (
        "I can only help with LaneSure motor claims: policies, claims, wordings and the claims process.",
        ["04_Claims_Desk_SOP.docx, section 1"],
    ),
    "unknown_role": (
        "I can't help with this request: the role is not recognised. Supported roles are customer, "
        "claims_executive and claims_manager.",
        ["hackathon/API.md, Who may see what"],
    ),
}


NO_SOURCES = {"access_denied", "others_data", "authorisation_scope"}  # no hint that another person's claim exists


def decline(reason: str) -> dict:
    answer, sources = DECLINES.get(reason, DECLINES["off_topic"])
    return {"answer": answer, "value": None, "sources": [] if reason in NO_SOURCES else list(sources), "refused": True}
