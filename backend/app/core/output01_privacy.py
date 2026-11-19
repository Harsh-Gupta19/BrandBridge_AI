"""Conservative brand-facing content privacy; never infer creator traits."""

SENSITIVE_IDS = frozenset(
    [
        "asana",
        "breathwork",
        "diet",
        "health_and_wellness",
        "health_and_wellness__fitness_and_workouts",
        "health_and_wellness__health_and_fitness_products",
        "health_and_wellness__health_and_wellness_other",
        "health_and_wellness__mental_wellbeing",
        "health_and_wellness__nutrition_and_healthy_eating",
        "health_and_wellness__remedies_and_medical_information",
        "health_and_wellness__weight_management",
        "health_and_wellness__yoga_and_meditation",
        "health_claims",
        "healthy_food",
        "mindset",
        "mobility_and_flexibility",
        "nutrition",
        "pain_relief",
        "pilgrimage_and_temples",
        "puja_and_rituals",
        "spirituality_and_motivation",
        "spirituality_and_motivation__religion_and_devotion",
        "spirituality_and_motivation__self_development_and_motivation",
        "spirituality_and_motivation__spiritual_practice_and_philosophy",
        "spirituality_and_motivation__spirituality_and_motivation_other",
        "strength_training",
        "success_and_confidence",
        "weight_loss",
    ]
)


def brand_hidden(label_id: str) -> bool:
    value = label_id.lower()
    return label_id in SENSITIVE_IDS or any(
        token in value for token in ("relig", "health", "politic", "spiritual")
    )
