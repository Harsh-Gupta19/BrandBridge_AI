import { Eye, EyeOff, Lock } from "lucide-react";
import { type ComponentProps, useState } from "react";

import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { trans } from "@/i18n";

import styles from "./AuthInput.module.scss";

export const PasswordInput = (props: Omit<ComponentProps<"input">, "type">) => {
  const [visible, setVisible] = useState(false);

  return (
    <InputGroup className={styles.field}>
      <InputGroupAddon className={styles.leadingIcon}>
        <Lock aria-hidden />
      </InputGroupAddon>
      <InputGroupInput type={visible ? "text" : "password"} className={styles.input} {...props} />
      <InputGroupAddon align="inline-end">
        <InputGroupButton
          size="icon-sm"
          aria-label={
            visible ? trans("auth.fields.hidePassword") : trans("auth.fields.showPassword")
          }
          aria-pressed={visible}
          onClick={() => setVisible((v) => !v)}
          className={styles.revealButton}
        >
          {visible ? <EyeOff /> : <Eye />}
        </InputGroupButton>
      </InputGroupAddon>
    </InputGroup>
  );
};
