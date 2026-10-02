import { useQuery } from "@tanstack/react-query";

import { healthService } from "@/services/Health/healthService";

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: ({ signal }) => healthService.get(signal),
  });
}
