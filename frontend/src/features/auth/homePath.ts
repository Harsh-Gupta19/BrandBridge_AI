import { paths } from "@/app/paths";

/**
 * Where a user lands after signing in when no earlier page asked for them. Everyone starts on
 * the home hub (A03), which reads their profiles and shows the next setup step per role.
 */
export function homePathFor() {
  return paths.dashboard.home;
}
