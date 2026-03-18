from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional
import uuid

from pydantic import BaseModel, Field


class CampaignBase(BaseModel):
    """Shared fields for campaign payloads."""

    name: str = Field(..., description="Human friendly campaign name")
    campaign_type: str = Field(..., description="Campaign type identifier, e.g. 'sales_call'")
    meta_fields: Dict[str, Any] = Field(
        default_factory=dict,
        description="Type-specific configuration fields for this campaign",
    )
    is_template: bool = Field(
        default=False,
        description="If true, this campaign can be reused as a template",
    )


class CampaignCreate(CampaignBase):
    """Payload for creating a new campaign."""

    user_id: Optional[str] = Field(
        default=None,
        description="Optional user identifier. For now this is not enforced.",
    )


class CampaignUpdate(BaseModel):
    """Partial update payload for a campaign."""

    name: Optional[str] = None
    campaign_type: Optional[str] = None
    meta_fields: Optional[Dict[str, Any]] = None
    is_template: Optional[bool] = None


class Campaign(CampaignBase):
    """Stored campaign model."""

    id: str
    user_id: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    meetings_run: int = 0
    tasks_detected: int = 0
    decisions_detected: int = 0
    emails_drafted: int = 0
    emails_sent: int = 0
    last_used_at: Optional[datetime] = None

    @classmethod
    def new(cls, payload: CampaignCreate) -> "Campaign":
        """Construct a new campaign instance from a create payload."""
        now = datetime.utcnow()
        return cls(
            id=str(uuid.uuid4()),
            user_id=payload.user_id,
            name=payload.name,
            campaign_type=payload.campaign_type,
            meta_fields=payload.meta_fields or {},
            is_template=payload.is_template,
            created_at=now,
            updated_at=now,
        )

