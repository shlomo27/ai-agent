"""What the assistant knows about a customer's business."""
from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, ConfigDict, Field


class _Part(BaseModel):
    # A profile saved by an earlier version may carry fields that are gone.
    model_config = ConfigDict(extra="ignore")


class TargetAudience(_Part):
    age_range: str = ""
    locations: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    interests: List[str] = Field(default_factory=list)
    pain_points: List[str] = Field(default_factory=list)
    profession: List[str] = Field(default_factory=list)


class MarketingGoals(_Part):
    primary_goal: str = ""
    secondary_goals: List[str] = Field(default_factory=list)
    monthly_budget: str = ""
    kpis: List[str] = Field(default_factory=list)


class ContentStrategy(_Part):
    tone: str = ""
    content_types: List[str] = Field(default_factory=list)
    posting_frequency: str = ""
    preferred_platforms: List[str] = Field(default_factory=list)
    brand_keywords: List[str] = Field(default_factory=list)
    avoid_topics: List[str] = Field(default_factory=list)


class BusinessProfile(_Part):
    business_name: str = ""
    website_url: str = ""
    description: str = ""
    product_service: str = ""
    unique_value: str = ""
    price_range: str = ""
    target_audience: TargetAudience = Field(default_factory=TargetAudience)
    goals: MarketingGoals = Field(default_factory=MarketingGoals)
    content_strategy: ContentStrategy = Field(default_factory=ContentStrategy)
    competitors: List[str] = Field(default_factory=list)
    onboarding_complete: bool = False

    @classmethod
    def load(cls, data: Dict[str, Any] | None) -> "BusinessProfile":
        """A stored profile, or an empty one when what is stored cannot be read."""
        try:
            return cls.model_validate(data or {})
        except ValueError:
            return cls()

    def lines(self) -> List[str]:
        """The filled-in fields only, one per line, for the assistant to read."""
        a, g, c = self.target_audience, self.goals, self.content_strategy
        rows = [
            ("Business name", self.business_name),
            ("Website", self.website_url),
            ("Description", self.description),
            ("Product or service", self.product_service),
            ("What sets it apart", self.unique_value),
            ("Prices", self.price_range),
            ("Audience age", a.age_range),
            ("Audience locations", a.locations),
            ("Audience languages", a.languages),
            ("Audience interests", a.interests),
            ("Audience professions", a.profession),
            ("Audience problems", a.pain_points),
            ("Main goal", g.primary_goal),
            ("Other goals", g.secondary_goals),
            ("Monthly budget", g.monthly_budget),
            ("Measured by", g.kpis),
            ("Tone", c.tone),
            ("Kinds of content", c.content_types),
            ("How often to post", c.posting_frequency),
            ("Preferred networks", c.preferred_platforms),
            ("Brand words", c.brand_keywords),
            ("Topics to avoid", c.avoid_topics),
            ("Competitors", self.competitors),
        ]
        out = []
        for name, value in rows:
            text = ", ".join(str(v) for v in value) if isinstance(value, list) else str(value or "")
            if text.strip():
                out.append(f"- {name}: {text.strip()}")
        return out
