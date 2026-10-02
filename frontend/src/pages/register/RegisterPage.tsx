import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, CircleAlert } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { AuthLayout } from "@/components/auth/AuthLayout";
import { EmailInput } from "@/components/auth/EmailInput";
import { PasswordInput } from "@/components/auth/PasswordInput";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { homePathFor } from "@/features/auth/homePath";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { Trans, trans } from "@/i18n";
import { authService } from "@/services/Auth/authService";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import { PasswordStrengthMeter } from "./PasswordStrengthMeter";
import styles from "./RegisterPage.module.scss";
import { RoleOptions } from "./RoleOptions";
import { PASSWORD_MIN_LENGTH, hasLetterAndNumber } from "./passwordStrength";

function createRegisterSchema() {
  const roleRequired = trans("auth.validation.roleRequired");
  return z.object({
    role: z.enum(["creator", "brand"], {
      required_error: roleRequired,
      invalid_type_error: roleRequired,
    }),
    email: z
      .string()
      .trim()
      .toLowerCase()
      .min(1, trans("auth.validation.emailRequired"))
      .email(trans("auth.validation.emailInvalid")),
    password: z
      .string()
      .min(
        PASSWORD_MIN_LENGTH,
        trans("auth.validation.passwordTooShort", { min: PASSWORD_MIN_LENGTH }),
      )
      .max(128, trans("auth.validation.passwordTooLong"))
      .refine(hasLetterAndNumber, trans("auth.validation.passwordNeedsLetterAndNumber")),
    terms: z.boolean().refine(Boolean, trans("auth.validation.termsRequired")),
  });
}

type RegisterValues = z.infer<ReturnType<typeof createRegisterSchema>>;

export function RegisterPage() {
  const formRef = useRef<HTMLFormElement>(null);
  const { navigateTo } = useAppNavigate();
  const signIn = useAuthStore((state) => state.signIn);

  const schema = useMemo(createRegisterSchema, []);
  const form = useForm<RegisterValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { email: "", password: "", terms: false },
  });

  const register = useApi(authService.register, {
    onError: (error) => {
      const fields: Record<string, keyof RegisterValues> = {
        email: "email",
        password: "password",
        role: "role",
        accepted_terms: "terms",
      };
      if (error.status === 409) form.setError("email", { message: error.message });
      for (const [key, message] of Object.entries(error.fieldErrors ?? {})) {
        if (fields[key]) form.setError(fields[key], { message });
      }
      focusFirstInvalid(formRef.current);
    },
  });

  const onSubmit = form.handleSubmit(
    async ({ role, email, password, terms }) => {
      const session = await register.execute({
        role: role === "creator" ? "CREATOR" : "BRAND",
        email,
        password,
        accepted_terms: terms,
      });
      if (!session) return;
      signIn(session, false);
      navigateTo(homePathFor(session.user), { replace: true });
    },
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <AuthLayout className={styles.root}>
      <Card className="w-full max-w-[27rem] gap-7 rounded-2xl shadow-sm [--card-spacing:--spacing(6)] sm:[--card-spacing:--spacing(7)]">
        <CardHeader className="gap-2">
          <CardTitle className="text-[1.625rem] font-bold tracking-tight">
            <h1>{trans("auth.register.title")}</h1>
          </CardTitle>
          <CardDescription className="text-[15px]">
            {trans("auth.register.subtitle")}
          </CardDescription>
        </CardHeader>

        <CardContent>
          <form ref={formRef} noValidate onSubmit={onSubmit}>
            <FieldGroup className="gap-6">
              <Controller
                control={form.control}
                name="role"
                render={({ field, fieldState }) => (
                  <FieldSet className="gap-2">
                    <FieldLegend variant="label" className="mb-1 text-sm font-semibold">
                      {trans("auth.register.roleLegend")}
                    </FieldLegend>
                    <RoleOptions
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      invalid={fieldState.invalid}
                      describedBy={fieldState.error ? "register-role-error" : "register-role-hint"}
                    />
                    {fieldState.error ? (
                      <FormError id="register-role-error" message={fieldState.error.message} />
                    ) : (
                      <FieldDescription id="register-role-hint">
                        {trans("auth.register.roleHint")}
                      </FieldDescription>
                    )}
                  </FieldSet>
                )}
              />

              <Controller
                control={form.control}
                name="email"
                render={({ field, fieldState }) => (
                  <Field className="gap-2">
                    <FieldLabel htmlFor="register-email" className="font-semibold">
                      {trans("auth.fields.workEmail")}
                    </FieldLabel>
                    <EmailInput
                      id="register-email"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      autoComplete="email"
                      placeholder={trans("auth.fields.emailPlaceholder")}
                      aria-invalid={fieldState.invalid}
                      aria-describedby={fieldState.error ? "register-email-error" : undefined}
                    />
                    <FormError id="register-email-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />

              <Controller
                control={form.control}
                name="password"
                render={({ field, fieldState }) => (
                  <Field className="gap-2">
                    <FieldLabel htmlFor="register-password" className="font-semibold">
                      {trans("auth.fields.password")}
                    </FieldLabel>
                    <PasswordInput
                      id="register-password"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      autoComplete="new-password"
                      placeholder={trans("auth.register.passwordPlaceholder", {
                        min: PASSWORD_MIN_LENGTH,
                      })}
                      aria-invalid={fieldState.invalid}
                      aria-describedby={
                        fieldState.error ? "register-password-error" : "register-password-hint"
                      }
                    />
                    <PasswordStrengthMeter password={field.value} />
                    {fieldState.error ? (
                      <FormError id="register-password-error" message={fieldState.error.message} />
                    ) : (
                      <FieldDescription id="register-password-hint">
                        {trans("auth.register.passwordHint", { min: PASSWORD_MIN_LENGTH })}
                      </FieldDescription>
                    )}
                  </Field>
                )}
              />

              <Controller
                control={form.control}
                name="terms"
                render={({ field, fieldState }) => (
                  <div className="grid gap-2">
                    <Field
                      orientation="horizontal"
                      className="items-start gap-3 rounded-lg bg-muted/70 px-4 py-3.5"
                    >
                      <Checkbox
                        id="register-terms"
                        checked={field.value}
                        onCheckedChange={(checked) => field.onChange(checked === true)}
                        onBlur={field.onBlur}
                        aria-invalid={fieldState.invalid}
                        aria-describedby={fieldState.error ? "register-terms-error" : undefined}
                        className="mt-0.5 bg-card"
                      />
                      <FieldLabel
                        htmlFor="register-terms"
                        className="leading-normal font-normal text-muted-foreground"
                      >
                        {trans("auth.register.terms")}
                      </FieldLabel>
                    </Field>
                    <FormError id="register-terms-error" message={fieldState.error?.message} />
                  </div>
                )}
              />

              {register.error ? (
                <Alert variant="destructive" className="border-destructive/30 bg-destructive/5">
                  <CircleAlert />
                  <AlertDescription>{register.error.message}</AlertDescription>
                </Alert>
              ) : null}

              <Button
                type="submit"
                size="lg"
                disabled={register.isLoading}
                className="h-11 w-full text-base font-bold"
              >
                {register.isLoading ? (
                  <>
                    <Spinner />
                    {trans("auth.register.submitting")}
                  </>
                ) : (
                  <>
                    {trans("auth.register.submit")}
                    <ArrowRight />
                  </>
                )}
              </Button>
            </FieldGroup>
          </form>
        </CardContent>
      </Card>

      <p className="text-[15px] text-muted-foreground">
        <Trans
          k="auth.register.haveAccount"
          values={{
            link: (text) => (
              <Link to={paths.login} className="font-semibold text-primary hover:underline">
                {text}
              </Link>
            ),
          }}
        />
      </p>
    </AuthLayout>
  );
}

export { RegisterPage as Component };
