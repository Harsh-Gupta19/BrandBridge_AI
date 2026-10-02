// Mirrors the planned Pydantic schemas in backend/app/schemas/auth.py.
export type UserRole = "creator" | "brand";

export type AuthUser = {
  id: string;
  email: string;
  roles: UserRole[];
};

export type LoginRequest = {
  email: string;
  password: string;
};

export type RegisterRequest = {
  email: string;
  password: string;
  role: UserRole;
};

export type AuthResponse = {
  access_token: string;
  token_type: "bearer";
  user: AuthUser;
};
