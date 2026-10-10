import { Eye, EyeOff, Lock } from "lucide-react";
import { type ComponentProps, useState } from "react";

import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group";
import { trans } from "@/i18n";

export const PasswordInput = (props: Omit<ComponentProps<"input">, "type">) => {
  const [visible, setVisible] = useState(false);

  return (
    <InputGroup className="h-11 bg-card">
      <InputGroupAddon className="pl-3.5">
        <Lock aria-hidden />
      </InputGroupAddon>
      <InputGroupInput type={visible ? "text" : "password"} className="text-[15px]" {...props} />
      <InputGroupAddon align="inline-end">
        <InputGroupButton
          size="icon-sm"
          aria-label={
            visible ? trans("auth.fields.hidePassword") : trans("auth.fields.showPassword")
          }
          aria-pressed={visible}
          onClick={() => setVisible((v) => !v)}
          className="text-muted-foreground hover:text-foreground"
        >
          {visible ? <EyeOff /> : <Eye />}
        </InputGroupButton>
      </InputGroupAddon>
    </InputGroup>
  );
};
