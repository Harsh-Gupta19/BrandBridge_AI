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
