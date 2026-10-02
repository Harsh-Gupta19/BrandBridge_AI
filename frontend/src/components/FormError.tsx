import { CircleAlert } from "lucide-react";

import { FieldError } from "@/components/ui/field";
import { cn } from "@/lib/utils";

type FormErrorProps = {
  id?: string;
  message?: string;
  className?: string;
};

// Inline field error with an icon. Give the input `aria-describedby={id}` so screen readers read it.
export function FormError({ id, message, className }: FormErrorProps) {
  if (!message) return null;

  return (
    <FieldError id={id} className={cn("flex items-center gap-1.5", className)}>
      <CircleAlert className="size-4 shrink-0" aria-hidden />
      {message}
    </FieldError>
  );
}
