"""Modelos ORM del módulo `application_call`.

Importa todos los modelos del módulo para registrarlos en `Base.metadata`.
"""

from app.modules.application_call.models.activity_invitation_model import (
    ActivityInvitation,
    InvitationStatus,
)
from app.modules.application_call.models.activity_staff_model import ActivityStaff
from app.modules.application_call.models.application_call_degree_model import (
    ApplicationCallDegree,
)
from app.modules.application_call.models.application_call_model import (
    ApplicationCall,
    CallStatus,
)
from app.modules.application_call.models.call_application_model import (
    ApplicationStatus,
    CallApplication,
)

__all__ = [
    "ActivityInvitation",
    "ActivityStaff",
    "ApplicationCall",
    "ApplicationCallDegree",
    "ApplicationStatus",
    "CallApplication",
    "CallStatus",
    "InvitationStatus",
]
