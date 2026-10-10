import { ArrowLeft, ArrowRight, CircleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { trans } from "@/i18n";
import type { AppError } from "@/services/apiError";

type SetupFooterProps = {
  onBack?: () => void;
  backLabel?: string;
  /** The submit button submits this form. Leave out to use `onContinue`. */
  formId?: string;
  onContinue?: () => void;
  continueLabel?: string;
  saving: boolean;
  error?: AppError;
  disabled?: boolean;
  /** Extra controls left of the primary button. */
  extra?: ReactNode;
};

// Bottom of every setup screen: Back, then "Save and continue" (saves through the API first).
export function SetupFooter({
  onBack,
  backLabel = trans("creatorSetup.actions.back"),
  formId,
  onContinue,
  continueLabel = trans("creatorSetup.actions.saveContinue"),
  saving,
  error,
  disabled,
  extra,
}: SetupFooterProps) {
  return (
    <div className="grid gap-4 border-t pt-6">
      {error ? (
        <Alert variant="destructive">
          <CircleAlert aria-hidden />
          <AlertTitle>{error.title}</AlertTitle>
          <AlertDescription>{error.message}</AlertDescription>
        </Alert>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {onBack ? (
          <Button type="button" variant="outline" size="lg" onClick={onBack}>
            <ArrowLeft data-icon="inline-start" />
            {backLabel}
          </Button>
        ) : (
          <span />
        )}
        <div className="flex flex-wrap items-center gap-3">
          {extra}
          <Button
            type={formId ? "submit" : "button"}
            form={formId}
            size="lg"
            onClick={formId ? undefined : onContinue}
            disabled={saving || disabled}
          >
            {saving ? (
              <>
                <Spinner />
                {trans("creatorSetup.actions.saving")}
              </>
            ) : (
              <>
                {continueLabel}
                <ArrowRight data-icon="inline-end" />
              </>
            )}
          </Button>
        </div>
      </div>
    </div>
  );
}
