// Mirrors backend/app/schemas/auth.py. Keep both in step.
export type UserRole = "CREATOR" | "BRAND" | "ADMIN";

/** Roles a person can pick for themselves at sign-up. */
export type SelfServiceRole = Exclude<UserRole, "ADMIN">;

export interface AuthUser {
  id: string;
  email: string;
  roles: UserRole[];
  is_active: boolean;
}

/** One held role's profile, as the role switcher shows it (v9 A03). */
export interface RoleProfileSummary {
  role: SelfServiceRole;
  /** null while that role's profile hasn't been created yet. */
  profile_id: string | null;
  display_name: string | null;
  initials: string;
  /** NOT_STARTED / DRAFT / PUBLISHED; null without a profile. */
  status: string | null;
  /** 0..1, worked out by the server. */
  completeness: number;
  publish_threshold: number;
  setup_step: string | null;
}

/** GET /auth/me and PUT /auth/me/active-role. */
export interface MeResponse extends AuthUser {
  /** The stored role (or the server's default); null when the user holds neither role. */
  active_role: UserRole | null;
  profiles: RoleProfileSummary[];
}

/** The refresh token never appears here: the API sets it as an httpOnly cookie. */
export interface AccessToken {
  access_token: string;
  token_type: "bearer";
  /** Access-token lifetime in seconds. */
  expires_in: number;
}

export interface AuthResponse {
  user: AuthUser;
  tokens: AccessToken;
}

export interface LoginRequest {
  email: string;
  password: string;
  /** Keep the refresh cookie after the browser closes. */
  remember: boolean;
}

export interface RegisterRequest {
  email: string;
  password: string;
  roles: SelfServiceRole[];
  creator_profile?: { display_name: string; bio: string; location: string };
  brand_profile?: { brand_name: string; industry: string; description: string };
  accepted_terms: boolean;
}

export interface LogoutResponse {
  detail: string;
}
