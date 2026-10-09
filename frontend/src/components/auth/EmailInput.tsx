import { Mail } from "lucide-react";
import type { ComponentProps } from "react";

import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";

export const EmailInput = (props: Omit<ComponentProps<"input">, "type">) => {
  return (
    <InputGroup className="h-11 bg-card">
      <InputGroupAddon className="pl-3.5">
        <Mail aria-hidden />
      </InputGroupAddon>
      <InputGroupInput
        type="email"
        inputMode="email"
        autoCapitalize="none"
        spellCheck={false}
        className="text-[15px]"
        {...props}
      />
    </InputGroup>
  );
};
