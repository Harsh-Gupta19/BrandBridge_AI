import { CircleAlert } from "lucide-react";

import { FieldError } from "@/components/ui/field";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./FormError.module.scss";

type FormErrorProps = {
  id?: string;
  message?: string;
  className?: string;
};

// Inline field error with an icon. Give the input `aria-describedby={id}` so screen readers read it.
export function FormError({ id, message, className }: FormErrorProps) {
  if (!message) return null;

  return (
    <FieldError id={id} className={mergeClassProp(styles.root, className)}>
      <CircleAlert className={styles.icon} aria-hidden />
      {message}
    </FieldError>
  );
}
