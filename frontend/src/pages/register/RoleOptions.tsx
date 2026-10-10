import { CircleCheck, Megaphone, Video, type LucideIcon } from "lucide-react";

import { FieldLabel } from "@/components/ui/field";
import { Checkbox } from "@/components/ui/checkbox";
import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./RoleOptions.module.scss";
type RegistrationRole = "creator" | "brand";

interface RoleOption {
  value: RegistrationRole;
  icon: LucideIcon;
}

const roles: RoleOption[] = [
  { value: "creator", icon: Video },
  { value: "brand", icon: Megaphone },
];

interface RoleOptionsProps {
  value: RegistrationRole[];
  onChange: (roles: RegistrationRole[]) => void;
  onBlur: () => void;
  invalid: boolean;
  describedBy?: string;
}

// Each card independently toggles a profile.
export const RoleOptions = ({ value, onChange, onBlur, invalid, describedBy }: RoleOptionsProps) => {
  return (
    <div role="group" onBlur={onBlur} aria-describedby={describedBy} className={styles.list}>
      {roles.map(({ value: role, icon: Icon }) => (
        <FieldLabel
          key={role}
          htmlFor={`role-${role}`}
          className={mergeClassProp(styles.option, invalid && styles.optionInvalid)}
        >
          <Checkbox
            id={`role-${role}`}
            checked={value.includes(role)}
            onCheckedChange={(checked) =>
              onChange(checked === true ? [...value, role] : value.filter((item) => item !== role))
            }
            aria-describedby={describedBy}
            aria-invalid={invalid}
            className={styles.checkbox}
          />
          <span className={styles.iconTile}>
            <Icon className={styles.icon} aria-hidden />
          </span>
          <span className={styles.text}>
            <span className={styles.title}>
              {trans(`auth.register.roles.${role}.title`)}
            </span>
            <span className={styles.description}>
              {trans(`auth.register.roles.${role}.description`)}
            </span>
          </span>
          <CircleCheck
            aria-hidden
            className={styles.checkMark}
          />
        </FieldLabel>
      ))}
    </div>
  );
};
