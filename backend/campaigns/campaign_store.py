from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Dict, List, Optional

from .models import Campaign, CampaignCreate, CampaignUpdate


class CampaignStore:
    """
    Lightweight JSON-backed storage for campaigns.

    This is intentionally simple for the MVP and keeps all campaigns
    in a single file on disk. FastAPI endpoints use this store.
    """

    def __init__(self, path: str = "data/campaigns.json") -> None:
        self.path = path
        self._campaigns: Dict[str, Campaign] = {}
        self._load()

    # ===== Public API =====

    def list_campaigns(self, user_id: Optional[str] = None) -> List[Campaign]:
        """Return all campaigns, optionally filtered by user_id."""
        if user_id is None:
            return list(self._campaigns.values())
        return [c for c in self._campaigns.values() if c.user_id == user_id]

    def get_campaign(self, campaign_id: str) -> Optional[Campaign]:
        return self._campaigns.get(campaign_id)

    def create_campaign(self, payload: CampaignCreate) -> Campaign:
        campaign = Campaign.new(payload)
        self._campaigns[campaign.id] = campaign
        self._save()
        return campaign

    def update_campaign(self, campaign_id: str, payload: CampaignUpdate) -> Optional[Campaign]:
        campaign = self._campaigns.get(campaign_id)
        if not campaign:
            return None

        update_data = payload.dict(exclude_unset=True)
        for key, value in update_data.items():
            setattr(campaign, key, value)

        campaign.updated_at = datetime.utcnow()
        self._campaigns[campaign_id] = campaign
        self._save()
        return campaign

    def delete_campaign(self, campaign_id: str) -> bool:
        if campaign_id not in self._campaigns:
            return False
        del self._campaigns[campaign_id]
        self._save()
        return True

    def record_meeting_outcome(
        self,
        campaign_id: str,
        *,
        tasks: int = 0,
        decisions: int = 0,
        emails_drafted: int = 0,
    ) -> None:
        """
        Increment lightweight performance metrics for a campaign.
        Safe no-op if campaign_id is unknown.
        """
        campaign = self._campaigns.get(campaign_id)
        if not campaign:
            return

        campaign.meetings_run += 1
        campaign.tasks_detected += max(tasks, 0)
        campaign.decisions_detected += max(decisions, 0)
        campaign.emails_drafted += max(emails_drafted, 0)
        campaign.updated_at = datetime.utcnow()
        campaign.last_used_at = datetime.utcnow()
        self._campaigns[campaign_id] = campaign
        self._save()

    def record_email_sent(self, campaign_id: str) -> None:
        """Increment sent-email count for a campaign. Safe no-op if unknown."""
        campaign = self._campaigns.get(campaign_id)
        if not campaign:
            return
        campaign.emails_sent += 1
        campaign.updated_at = datetime.utcnow()
        campaign.last_used_at = datetime.utcnow()
        self._campaigns[campaign_id] = campaign
        self._save()

    def duplicate_campaign(self, campaign_id: str, *, new_name: Optional[str] = None) -> Optional[Campaign]:
        original = self._campaigns.get(campaign_id)
        if not original:
            return None

        payload = CampaignCreate(
            name=new_name or f"{original.name} (Copy)",
            campaign_type=original.campaign_type,
            meta_fields=dict(original.meta_fields or {}),
            is_template=original.is_template,
            user_id=original.user_id,
        )
        return self.create_campaign(payload)

    # ===== Persistence helpers =====

    def _load(self) -> None:
        """Load campaigns from disk if the file exists."""
        if not self.path:
            return

        os.makedirs(os.path.dirname(self.path), exist_ok=True)

        if not os.path.exists(self.path):
            self._campaigns = {}
            return

        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            self._campaigns = {}
            return

        campaigns: Dict[str, Campaign] = {}
        for item in raw:
            try:
                created_at = datetime.fromisoformat(item["created_at"])
                updated_at = datetime.fromisoformat(item["updated_at"])
                item = {**item, "created_at": created_at, "updated_at": updated_at}
                campaign = Campaign(**item)
                campaigns[campaign.id] = campaign
            except Exception:
                continue

        self._campaigns = campaigns

    def _save(self) -> None:
        """Persist campaigns to disk as JSON."""
        if not self.path:
            return

        os.makedirs(os.path.dirname(self.path), exist_ok=True)

        data = []
        for c in self._campaigns.values():
            obj = c.dict()
            obj["created_at"] = c.created_at.isoformat()
            obj["updated_at"] = c.updated_at.isoformat()
            data.append(obj)

        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

