export const PASSWORD_MIN_LENGTH = 8;

export type PasswordStrengthLevel = "tooShort" | "weak" | "fair" | "good" | "strong";

export type PasswordStrength = {
  /** 0 = too short, 4 = strong. Matches the number of filled meter segments. */
  score: 0 | 1 | 2 | 3 | 4;
  level: PasswordStrengthLevel;
};

const levels: PasswordStrengthLevel[] = ["tooShort", "weak", "fair", "good", "strong"];

export function hasLetterAndNumber(password: string) {
  return /[A-Za-z]/.test(password) && /\d/.test(password);
}

export function getPasswordStrength(password: string): PasswordStrength {
  if (password.length < PASSWORD_MIN_LENGTH) return { score: 0, level: "tooShort" };

  let score = 1;
  if (hasLetterAndNumber(password)) score += 1;
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score += 1;
  if (/[^A-Za-z0-9]/.test(password) || password.length >= 12) score += 1;

  const clamped = Math.min(score, 4) as PasswordStrength["score"];
  return { score: clamped, level: levels[clamped] };
}
