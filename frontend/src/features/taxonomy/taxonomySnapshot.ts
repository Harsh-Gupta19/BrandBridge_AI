// GENERATED from backend/app/core/taxonomy/brandbridge_taxonomy.json (1.1-draft) and
// legacy_crosswalk.json. Do not edit by hand: the backend files are the definition and
// taxonomySnapshot.test.ts fails when this copy differs. It gives category names without a request
// (labels on cards) and is what the pickers show until GET /taxonomy answers.
import type { LegacyCategory } from "@/types/taxonomy";

export const TAXONOMY_VERSION = "1.1-draft";

export interface CategoryOption {
  /** Taxonomy category id (what is stored). */
  value: string;
  label: string;
  subcategories: { value: string; label: string }[];
}

export const CATEGORY_OPTIONS: CategoryOption[] = [
  {
    "value": "food_and_cooking",
    "label": "Food & cooking",
    "subcategories": [
      {
        "value": "food_and_cooking__cooking_techniques_and_kitchen",
        "label": "Cooking techniques & kitchen"
      },
      {
        "value": "food_and_cooking__food_experiences_and_challenges",
        "label": "Food experiences & challenges"
      },
      {
        "value": "food_and_cooking__recipes",
        "label": "Recipes"
      },
      {
        "value": "food_and_cooking__restaurants_and_eating_out",
        "label": "Restaurants & eating out"
      },
      {
        "value": "food_and_cooking__food_and_cooking_other",
        "label": "Food & cooking: other"
      }
    ]
  },
  {
    "value": "health_and_wellness",
    "label": "Health & wellness",
    "subcategories": [
      {
        "value": "health_and_wellness__fitness_and_workouts",
        "label": "Fitness & workouts"
      },
      {
        "value": "health_and_wellness__health_and_fitness_products",
        "label": "Health & fitness products"
      },
      {
        "value": "health_and_wellness__mental_wellbeing",
        "label": "Mental wellbeing"
      },
      {
        "value": "health_and_wellness__nutrition_and_healthy_eating",
        "label": "Nutrition & healthy eating"
      },
      {
        "value": "health_and_wellness__remedies_and_medical_information",
        "label": "Remedies & medical information"
      },
      {
        "value": "health_and_wellness__weight_management",
        "label": "Weight management"
      },
      {
        "value": "health_and_wellness__yoga_and_meditation",
        "label": "Yoga & meditation"
      },
      {
        "value": "health_and_wellness__health_and_wellness_other",
        "label": "Health & wellness: other"
      }
    ]
  },
  {
    "value": "beauty_and_personal_care",
    "label": "Beauty & personal care",
    "subcategories": [
      {
        "value": "beauty_and_personal_care__beauty_products_and_fragrances",
        "label": "Beauty products & fragrances"
      },
      {
        "value": "beauty_and_personal_care__grooming",
        "label": "Grooming"
      },
      {
        "value": "beauty_and_personal_care__haircare",
        "label": "Haircare"
      },
      {
        "value": "beauty_and_personal_care__makeup",
        "label": "Makeup"
      },
      {
        "value": "beauty_and_personal_care__skincare",
        "label": "Skincare"
      },
      {
        "value": "beauty_and_personal_care__beauty_and_personal_care_other",
        "label": "Beauty & personal care: other"
      }
    ]
  },
  {
    "value": "fashion",
    "label": "Fashion",
    "subcategories": [
      {
        "value": "fashion__accessories_and_jewellery",
        "label": "Accessories & jewellery"
      },
      {
        "value": "fashion__clothing_and_styling",
        "label": "Clothing & styling"
      },
      {
        "value": "fashion__fashion_shopping",
        "label": "Fashion shopping"
      },
      {
        "value": "fashion__tailoring_and_sewing",
        "label": "Tailoring & sewing"
      },
      {
        "value": "fashion__fashion_other",
        "label": "Fashion: other"
      }
    ]
  },
  {
    "value": "travel",
    "label": "Travel",
    "subcategories": [
      {
        "value": "travel__accommodation",
        "label": "Accommodation"
      },
      {
        "value": "travel__destinations_and_travel_vlogs",
        "label": "Destinations & travel vlogs"
      },
      {
        "value": "travel__heritage_and_culture",
        "label": "Heritage & culture"
      },
      {
        "value": "travel__itineraries_and_travel_advice",
        "label": "Itineraries & travel advice"
      },
      {
        "value": "travel__nature_and_adventure",
        "label": "Nature & adventure"
      },
      {
        "value": "travel__travel_other",
        "label": "Travel: other"
      }
    ]
  },
  {
    "value": "tech_and_gadgets",
    "label": "Tech & gadgets",
    "subcategories": [
      {
        "value": "tech_and_gadgets__home_appliances_and_products",
        "label": "Home appliances & products"
      },
      {
        "value": "tech_and_gadgets__smartphones_and_gadgets",
        "label": "Smartphones & gadgets"
      },
      {
        "value": "tech_and_gadgets__software_and_ai",
        "label": "Software & AI"
      },
      {
        "value": "tech_and_gadgets__tech_help_and_troubleshooting",
        "label": "Tech help & troubleshooting"
      },
      {
        "value": "tech_and_gadgets__tech_news",
        "label": "Tech news"
      },
      {
        "value": "tech_and_gadgets__tech_and_gadgets_other",
        "label": "Tech & gadgets: other"
      }
    ]
  },
  {
    "value": "music_and_dance",
    "label": "Music & dance",
    "subcategories": [
      {
        "value": "music_and_dance__dance",
        "label": "Dance"
      },
      {
        "value": "music_and_dance__devotional_music",
        "label": "Devotional music"
      },
      {
        "value": "music_and_dance__regional_and_folk_music",
        "label": "Regional & folk music"
      },
      {
        "value": "music_and_dance__songs_and_music_general",
        "label": "Songs & music (general)"
      },
      {
        "value": "music_and_dance__theatre_and_stage",
        "label": "Theatre & stage"
      },
      {
        "value": "music_and_dance__music_and_dance_other",
        "label": "Music & dance: other"
      }
    ]
  },
  {
    "value": "comedy",
    "label": "Comedy",
    "subcategories": [
      {
        "value": "comedy__family_and_relationship_comedy",
        "label": "Family & relationship comedy"
      },
      {
        "value": "comedy__sketches_and_skits",
        "label": "Sketches & skits"
      },
      {
        "value": "comedy__comedy_other",
        "label": "Comedy: other"
      }
    ]
  },
  {
    "value": "film_and_tv",
    "label": "Film & TV",
    "subcategories": [
      {
        "value": "film_and_tv__film_and_tv_content",
        "label": "Film & TV content"
      },
      {
        "value": "film_and_tv__horror_and_story_narration",
        "label": "Horror & story narration"
      },
      {
        "value": "film_and_tv__film_and_tv_other",
        "label": "Film & TV: other"
      }
    ]
  },
  {
    "value": "kids_and_parenting",
    "label": "Kids & parenting",
    "subcategories": [
      {
        "value": "kids_and_parenting__kids_learning",
        "label": "Kids learning"
      },
      {
        "value": "kids_and_parenting__kids_stories_and_animation",
        "label": "Kids stories & animation"
      },
      {
        "value": "kids_and_parenting__parenting_and_baby_care",
        "label": "Parenting & baby care"
      },
      {
        "value": "kids_and_parenting__rhymes_and_kids_music",
        "label": "Rhymes & kids music"
      },
      {
        "value": "kids_and_parenting__toys_and_play",
        "label": "Toys & play"
      },
      {
        "value": "kids_and_parenting__kids_and_parenting_other",
        "label": "Kids & parenting: other"
      }
    ]
  },
  {
    "value": "education_and_finance",
    "label": "Education & finance",
    "subcategories": [
      {
        "value": "education_and_finance__academic_subjects_and_gk",
        "label": "Academic subjects & GK"
      },
      {
        "value": "education_and_finance__business_and_entrepreneurship",
        "label": "Business & entrepreneurship"
      },
      {
        "value": "education_and_finance__exam_preparation",
        "label": "Exam preparation"
      },
      {
        "value": "education_and_finance__language_learning",
        "label": "Language learning"
      },
      {
        "value": "education_and_finance__personal_finance_and_investing",
        "label": "Personal finance & investing"
      },
      {
        "value": "education_and_finance__education_and_finance_other",
        "label": "Education & finance: other"
      }
    ]
  },
  {
    "value": "lifestyle_and_daily_life",
    "label": "Lifestyle & daily life",
    "subcategories": [
      {
        "value": "lifestyle_and_daily_life__daily_life_and_vlogs",
        "label": "Daily life & vlogs"
      },
      {
        "value": "lifestyle_and_daily_life__family_and_relationships",
        "label": "Family & relationships"
      },
      {
        "value": "lifestyle_and_daily_life__festivals_culture_and_religion",
        "label": "Festivals, culture & religion"
      },
      {
        "value": "lifestyle_and_daily_life__home_and_interiors",
        "label": "Home & interiors"
      },
      {
        "value": "lifestyle_and_daily_life__shopping_and_products",
        "label": "Shopping & products"
      },
      {
        "value": "lifestyle_and_daily_life__lifestyle_and_daily_life_other",
        "label": "Lifestyle & daily life: other"
      }
    ]
  },
  {
    "value": "spirituality_and_motivation",
    "label": "Spirituality & motivation",
    "subcategories": [
      {
        "value": "spirituality_and_motivation__religion_and_devotion",
        "label": "Religion & devotion"
      },
      {
        "value": "spirituality_and_motivation__self_development_and_motivation",
        "label": "Self-development & motivation"
      },
      {
        "value": "spirituality_and_motivation__spiritual_practice_and_philosophy",
        "label": "Spiritual practice & philosophy"
      },
      {
        "value": "spirituality_and_motivation__spirituality_and_motivation_other",
        "label": "Spirituality & motivation: other"
      }
    ]
  },
  {
    "value": "other",
    "label": "Other",
    "subcategories": [
      {
        "value": "other__art_and_crafts",
        "label": "Art & crafts"
      },
      {
        "value": "other__auto_and_vehicles",
        "label": "Auto & vehicles"
      },
      {
        "value": "other__gaming",
        "label": "Gaming"
      },
      {
        "value": "other__other_other",
        "label": "Other: other"
      }
    ]
  }
];

export const LEGACY_CATEGORIES: LegacyCategory[] = [
  {
    "legacy_value": "abstract",
    "category_id": "spirituality_and_motivation",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "art",
    "category_id": "other",
    "subcategory_id": "other__art_and_crafts",
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "auto",
    "category_id": "other",
    "subcategory_id": "other__auto_and_vehicles",
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "beauty",
    "category_id": "beauty_and_personal_care",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "comedy",
    "category_id": "comedy",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "dance",
    "category_id": "music_and_dance",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "education",
    "category_id": "education_and_finance",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "entertainment",
    "category_id": null,
    "subcategory_id": null,
    "needs_confirmation": true,
    "options": [
      "music_and_dance",
      "comedy",
      "film_and_tv"
    ],
    "write_options": []
  },
  {
    "legacy_value": "fashion",
    "category_id": "fashion",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "film",
    "category_id": "film_and_tv",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "finance",
    "category_id": "education_and_finance",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "fitness",
    "category_id": "health_and_wellness",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "food",
    "category_id": "food_and_cooking",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "gaming",
    "category_id": "other",
    "subcategory_id": "other__gaming",
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "health",
    "category_id": "health_and_wellness",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "kids",
    "category_id": "kids_and_parenting",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "lifestyle",
    "category_id": "lifestyle_and_daily_life",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "music",
    "category_id": "music_and_dance",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "nutrition",
    "category_id": "health_and_wellness",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "parenting",
    "category_id": "kids_and_parenting",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "personal",
    "category_id": "lifestyle_and_daily_life",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "pets",
    "category_id": "other",
    "subcategory_id": "other__other_other",
    "needs_confirmation": false,
    "options": [],
    "write_options": [
      "lifestyle_and_daily_life",
      "other"
    ]
  },
  {
    "legacy_value": "sports",
    "category_id": "other",
    "subcategory_id": "other__other_other",
    "needs_confirmation": false,
    "options": [],
    "write_options": [
      "health_and_wellness__fitness_and_workouts"
    ]
  },
  {
    "legacy_value": "sustainability",
    "category_id": "other",
    "subcategory_id": "other__other_other",
    "needs_confirmation": false,
    "options": [],
    "write_options": [
      "lifestyle_and_daily_life__home_and_interiors",
      "other"
    ]
  },
  {
    "legacy_value": "tech",
    "category_id": "tech_and_gadgets",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "technology",
    "category_id": "tech_and_gadgets",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "travel",
    "category_id": "travel",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  },
  {
    "legacy_value": "yoga",
    "category_id": "health_and_wellness",
    "subcategory_id": null,
    "needs_confirmation": false,
    "options": [],
    "write_options": []
  }
];
