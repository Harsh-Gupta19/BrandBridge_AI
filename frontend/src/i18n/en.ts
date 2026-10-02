// English copy for the whole app. Every user-facing string lives here.
//
// Placeholders:
//   $name             -> replaced by values.name               trans("auth.validation.passwordTooShort", { min: 8 })
//   <tag>text</tag>   -> wrapped by a renderer in <Trans>      <Trans k="auth.login.noAccount" values={{ link: (text) => <Link>{text}</Link> }} />
//   <tag/>            -> replaced by values.tag (text or node)
export const en = {
  common: {
    appName: "BrandBridge AI",
    loading: "Loading…",
    footer: "IIT Bombay · AI/ML in Practice · Team T02",
    placeholderBadge: "Phase 1 placeholder",
  },

  nav: {
    label: "Primary navigation",
    home: "Home",
    creatorPortal: "Creator Portal",
    brandPortal: "Brand Portal",
    campaigns: "Campaigns",
    creators: "Creators",
    recommendations: "Recommendations",
    proposals: "Proposals",
    profile: "Profile",
  },

  auth: {
    signOut: "Sign out",
    fields: {
      email: "Email",
      workEmail: "Email",
      emailPlaceholder: "you@company.com",
      password: "Password",
      passwordPlaceholder: "Enter your password",
      showPassword: "Show password",
      hidePassword: "Hide password",
    },
    validation: {
      emailRequired: "Enter your email address",
      emailInvalid: "That does not look like an email address",
      passwordRequired: "Enter your password",
      passwordTooLong: "Use at most 128 characters",
      passwordTooShort: "Use at least $min characters",
      passwordNeedsLetterAndNumber: "Include at least one letter and one number",
      creatorNameRequired: "Enter your creator display name",
      brandNameRequired: "Enter your brand name",
      profileTooLong: "This profile detail is too long",
      roleRequired: "Choose how you will use BrandBridge",
      termsRequired: "You need to accept the terms to continue",
    },
    strength: {
      label: "Password strength",
      tooShort: "Too short",
      weak: "Weak",
      fair: "Fair",
      good: "Good",
      strong: "Strong",
    },
    login: {
      title: "Welcome back",
      subtitle: "Sign in to pick up where you left off.",
      rememberMe: "Keep me signed in",
      forgotPassword: "Forgot password?",
      submit: "Sign in",
      submitting: "Signing in…",
      noAccount: "New to BrandBridge? <link>Create an account</link>",
    },
    register: {
      title: "Create your account",
      subtitle: "Set up in under two minutes.",
      roleLegend: "How will you use BrandBridge?",
      roleHint: "Select creator, brand, or both. Each selected profile has its own details.",
      creatorDetails: "Creator details",
      creatorName: "Creator display name",
      creatorBio: "Creator bio (optional)",
      creatorLocation: "Location (optional)",
      brandDetails: "Brand details",
      brandName: "Brand name",
      brandIndustry: "Industry (optional)",
      brandDescription: "Brand description (optional)",
      roles: {
        creator: {
          title: "I'm a creator",
          description: "Set your rates, connect accounts, get matched to campaigns.",
        },
        brand: {
          title: "I'm a brand",
          description: "Describe a campaign, get a ranked and explainable shortlist.",
        },
      },
      passwordPlaceholder: "At least $min characters",
      passwordHint: "At least $min characters, including a letter and a number.",
      terms: "I accept the terms of use and the privacy policy.",
      submit: "Create account",
      submitting: "Creating account…",
      haveAccount: "Already have an account? <link>Sign in</link>",
    },
    forgotPassword: {
      title: "Reset your password",
      subtitle:
        "Self-service password reset is coming soon. Until then, ask your team admin to reset it.",
      backToLogin: "Remembered it? <link>Back to sign in</link>",
    },
    panel: {
      slidesLabel: "BrandBridge highlights",
      goToSlide: "Show highlight $number of $total",
      twoSided: {
        eyebrow: "Two-sided matching",
        title: "Every match scored from both sides.",
        body: "A pairing only one party would accept never reaches the top of the list — and every number behind it is stored, sourced and inspectable.",
      },
      twoDirections: {
        eyebrow: "One account, two directions",
        title: "Discovery that runs both ways.",
        body: "The same scoring engine ranks creators for a campaign and campaigns for a creator. Direction is a parameter, not a second product.",
        brandEyebrow: "Brand finds creators",
        brandFlow: "Campaign brief → confirmed requirements → ranked shortlist",
        brandQuestion: "Is this creator worth the budget?",
        creatorEyebrow: "Creator finds campaigns",
        creatorFlow: "Profile and rate card → opportunity feed → proposal",
        creatorQuestion: "Is this campaign worth my audience?",
      },
      explainable: {
        eyebrow: "Explainable by design",
        title: "Every number on the page has a source.",
        body: "Scores are computed, stored and stamped with a model version. The language model narrates that evidence — it never invents a figure.",
      },
      sampleMatch: {
        initials: "PN",
        name: "Priya Nair",
        meta: "Millet recipes · 46k subscribers · Mumbai",
        forBrand: "For the brand",
        forCreator: "For the creator",
        note: "Lower on her side: the quoted fee sits exactly at your budget cap.",
      },
    },
  },

  errors: {
    network: {
      title: "Can't reach the server",
      message: "Check your internet connection and try again.",
    },
    unauthorized: { title: "Please sign in again", message: "Your session has expired." },
    forbidden: {
      title: "You don't have access",
      message: "Your current role can't open this page.",
    },
    notFound: {
      title: "Not found",
      message: "The page or record you're looking for doesn't exist.",
    },
    validation: {
      title: "Some details need fixing",
      message: "Please review the highlighted fields.",
    },
    server: {
      title: "Something went wrong on our side",
      message: "Please try again in a moment.",
    },
    chunkLoad: {
      title: "A new version is available",
      message: "Reload the page to get the latest version.",
    },
    unknown: { title: "Something went wrong", message: "Please try again." },
    errorCode: "Error code $status",
    tryAgain: "Try again",
    reload: "Reload",
    goHome: "Go to home",
    goToLogin: "Go to login",
  },

  home: {
    badge: "Phase 1 - Engineering Foundation",
    tagline: "Connecting creators and brands through intelligent matching.",
    portalsLabel: "Portal entry points",
    creatorPortalDescription: "Profiles, rate cards, proposals, and campaign discovery.",
    brandPortalDescription: "Campaigns, creator search, invitations, and approvals.",
  },

  pages: {
    creatorPortal: {
      title: "Creator Portal",
      description: "Creator profile, audience, rate card, and proposal workflows will live here.",
    },
    brandPortal: {
      title: "Brand Portal",
      description:
        "Brand profile, campaigns, creator search, and approval workflows will live here.",
    },
    campaigns: {
      title: "Campaigns",
      description: "Campaign browsing and campaign management views will be built here.",
    },
    campaignDetail: {
      title: "Campaign $id",
      description:
        "Campaign details, requirements, recommendations, and proposal actions will be shown here.",
    },
    creators: {
      title: "Creators",
      description:
        "Creator search, filters, profile cards, and ranking evidence will be built here.",
    },
    creatorDetail: {
      title: "Creator $id",
      description:
        "Creator profile, audience metrics, rate cards, and collaboration history will be shown here.",
    },
    recommendations: {
      title: "Recommendations",
      description:
        "ML scores, semantic matches, explanations, and approval steps will be added here.",
    },
    proposals: {
      title: "Proposals",
      description:
        "Creator proposal drafting, submission, and brand review workflows will be built here.",
    },
    profile: {
      title: "User Profile",
      description: "Account details, role switching, and notification preferences will live here.",
    },
  },
};
