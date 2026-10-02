// Mirrors backend/app/schemas/auth.py. Keep both in step.
export type UserRole = "CREATOR" | "BRAND" | "ADMIN";

/** Roles a person can pick for themselves at sign-up. */
export type SelfServiceRole = Exclude<UserRole, "ADMIN">;

export type AuthUser = {
  id: string;
  email: string;
  roles: UserRole[];
  is_active: boolean;
};

export type TokenPair = {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  /** Access-token lifetime in seconds. */
  expires_in: number;
};

export type AuthResponse = {
  user: AuthUser;
  tokens: TokenPair;
};

export type LoginRequest = {
  email: string;
  password: string;
};

export type RegisterRequest = {
  email: string;
  password: string;
  roles: SelfServiceRole[];
  creator_profile?: { display_name: string; bio: string; location: string };
  brand_profile?: { brand_name: string; industry: string; description: string };
  accepted_terms: boolean;
};

export type RefreshRequest = { refresh_token: string };
export type LogoutResponse = { detail: string };
