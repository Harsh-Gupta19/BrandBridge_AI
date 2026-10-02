import { CircleCheck, Megaphone, Video, type LucideIcon } from "lucide-react";

import { FieldLabel } from "@/components/ui/field";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import type { UserRole } from "@/types/auth";

const roles: { value: UserRole; icon: LucideIcon }[] = [
  { value: "creator", icon: Video },
  { value: "brand", icon: Megaphone },
];

type RoleOptionsProps = {
  value: UserRole | undefined;
  onChange: (role: UserRole) => void;
  onBlur: () => void;
  invalid: boolean;
  describedBy?: string;
};

// Two selectable cards. The radio itself is visually hidden; the whole card is its label.
export function RoleOptions({ value, onChange, onBlur, invalid, describedBy }: RoleOptionsProps) {
  return (
    <RadioGroup
      value={value ?? ""}
      onValueChange={(next) => onChange(next as UserRole)}
      onBlur={onBlur}
      aria-describedby={describedBy}
      className="gap-3"
    >
      {roles.map(({ value: role, icon: Icon }) => (
        <FieldLabel
          key={role}
          htmlFor={`role-${role}`}
          className={cn(
            "group/role relative w-full cursor-pointer items-start gap-4 rounded-xl border-2 bg-card p-4 transition-colors",
            "hover:bg-muted/50 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50",
            "has-[[data-state=checked]]:border-primary has-[[data-state=checked]]:bg-primary/5",
            invalid ? "border-destructive/50" : "border-input",
          )}
        >
          <RadioGroupItem
            id={`role-${role}`}
            value={role}
            aria-invalid={invalid}
            // `absolute` overrides the base `relative` so the hidden radio takes no space in the row.
            className="absolute sr-only"
          />
          <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground transition-colors group-has-[[data-state=checked]]/role:bg-primary group-has-[[data-state=checked]]/role:text-primary-foreground">
            <Icon className="size-5" aria-hidden />
          </span>
          <span className="grid gap-1 pr-6">
            <span className="text-base font-semibold text-foreground group-has-[[data-state=checked]]/role:text-primary">
              {trans(`auth.register.roles.${role}.title`)}
            </span>
            <span className="text-sm leading-normal font-normal text-muted-foreground">
              {trans(`auth.register.roles.${role}.description`)}
            </span>
          </span>
          <CircleCheck
            aria-hidden
            className="absolute top-3 right-3 hidden size-6 fill-primary text-primary-foreground group-has-[[data-state=checked]]/role:block"
          />
        </FieldLabel>
      ))}
    </RadioGroup>
  );
}
