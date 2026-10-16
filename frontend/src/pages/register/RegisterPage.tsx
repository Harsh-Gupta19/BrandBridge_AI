import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, CircleAlert } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link } from "react-router-dom";
import { z as zod } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { RequiredMark } from "@/components/RequiredMark";
import { AuthLayout } from "@/components/auth/AuthLayout";
import authForm from "@/components/auth/AuthForm.module.scss";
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
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import { homePathFor } from "@/features/auth/homePath";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { Trans, trans } from "@/i18n";
import { authService } from "@/services/Auth/authService";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import { PasswordStrengthMeter } from "./PasswordStrengthMeter";
import { RoleOptions } from "./RoleOptions";
import { PASSWORD_MIN_LENGTH, hasLetterAndNumber } from "./passwordStrength";

import styles from "./RegisterPage.module.scss";

const createRegistrationFormSchema = () => {
  const roleRequired = trans("auth.validation.roleRequired");
  return zod
    .object({
      roles: zod.array(zod.enum(["creator", "brand"])).min(1, roleRequired),
      creatorName: zod.string().trim(),
      creatorBio: zod.string().trim(),
      creatorLocation: zod.string().trim(),
      brandName: zod.string().trim(),
      brandIndustry: zod.string().trim(),
      brandDescription: zod.string().trim(),
      email: zod
        .string()
        .trim()
        .toLowerCase()
        .min(1, trans("auth.validation.emailRequired"))
        .email(trans("auth.validation.emailInvalid")),
      password: zod
        .string()
        .min(
          PASSWORD_MIN_LENGTH,
          trans("auth.validation.passwordTooShort", { min: PASSWORD_MIN_LENGTH }),
        )
        .max(128, trans("auth.validation.passwordTooLong"))
        .refine(hasLetterAndNumber, trans("auth.validation.passwordNeedsLetterAndNumber")),
      terms: zod.boolean().refine(Boolean, trans("auth.validation.termsRequired")),
    })
    .superRefine((values, ctx) => {
      const limits = [
        ["creator", "creatorName", 255],
        ["creator", "creatorBio", 5000],
        ["creator", "creatorLocation", 120],
        ["brand", "brandName", 255],
        ["brand", "brandIndustry", 120],
        ["brand", "brandDescription", 5000],
      ] as const;
      for (const [role, field, max] of limits) {
        if (values.roles.includes(role) && values[field].length > max) {
          ctx.addIssue({
            code: zod.ZodIssueCode.custom,
            path: [field],
            message: trans("auth.validation.profileTooLong"),
          });
        }
      }
      if (values.roles.includes("creator") && !values.creatorName) {
        ctx.addIssue({
          code: zod.ZodIssueCode.custom,
          path: ["creatorName"],
          message: trans("auth.validation.creatorNameRequired"),
        });
      }
      if (values.roles.includes("brand") && !values.brandName) {
        ctx.addIssue({
          code: zod.ZodIssueCode.custom,
          path: ["brandName"],
          message: trans("auth.validation.brandNameRequired"),
        });
      }
    });
};

type RegistrationFormValues = zod.infer<ReturnType<typeof createRegistrationFormSchema>>;

export const RegisterPage = () => {
  const formRef = useRef<HTMLFormElement>(null);
  const { navigateTo } = useAppNavigate();
  const signIn = useAuthStore((state) => state.signIn);

  const schema = useMemo(createRegistrationFormSchema, []);
  const form = useForm<RegistrationFormValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      roles: [],
      email: "",
      password: "",
      terms: false,
      creatorName: "",
      creatorBio: "",
      creatorLocation: "",
      brandName: "",
      brandIndustry: "",
      brandDescription: "",
    },
  });

  const selectedRoles = form.watch("roles");

  const register = useApi(authService.register, {
    onError: (error) => {
      const fields: Record<string, keyof RegistrationFormValues> = {
        email: "email",
        password: "password",
        roles: "roles",
        creator_profile: "creatorName",
        brand_profile: "brandName",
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
    async ({ roles, email, password, terms, ...details }) => {
      const session = await register.execute({
        roles: roles.map((role) => (role === "creator" ? "CREATOR" : "BRAND")),
        ...(roles.includes("creator")
          ? {
              creator_profile: {
                display_name: details.creatorName,
                bio: details.creatorBio,
                location: details.creatorLocation,
              },
            }
          : {}),
        ...(roles.includes("brand")
          ? {
              brand_profile: {
                brand_name: details.brandName,
                industry: details.brandIndustry,
                description: details.brandDescription,
              },
            }
          : {}),
        email,
        password,
        accepted_terms: terms,
      });
      if (!session) return;
      signIn(session);
      navigateTo(homePathFor(), { replace: true });
    },
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <AuthLayout className={styles.root}>
      <Card className={mergeClassProp(authForm.card, styles.card)}>
        <CardHeader className={authForm.header}>
          <CardTitle className={authForm.title}>
            <h1>{trans("auth.register.title")}</h1>
          </CardTitle>
          <CardDescription className={authForm.subtitle}>
            {trans("auth.register.subtitle")}
          </CardDescription>
        </CardHeader>

        <CardContent>
          <form ref={formRef} noValidate onSubmit={onSubmit}>
            <FieldGroup className={authForm.fields}>
              <Controller
                control={form.control}
                name="roles"
                render={({ field, fieldState }) => (
                  <FieldSet className={styles.roleSet}>
                    <FieldLegend variant="label" className={styles.roleLegend}>
                      {trans("auth.register.roleLegend")}
                      <RequiredMark />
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

              {selectedRoles.includes("creator") ? (
                <FieldSet className={styles.profileDetails}>
                  <FieldLegend variant="label">{trans("auth.register.creatorDetails")}</FieldLegend>
                  {(["creatorName", "creatorBio", "creatorLocation"] as const).map((name) => (
                    <Controller
                      key={name}
                      control={form.control}
                      name={name}
                      render={({ field, fieldState }) => (
                        <Field className={authForm.field}>
                          <FieldLabel htmlFor={`register-${name}`}>
                            {trans(`auth.register.${name}`)}
                            {name === "creatorName" ? <RequiredMark /> : null}
                          </FieldLabel>
                          <Input
                            id={`register-${name}`}
                            name={field.name}
                            value={field.value}
                            onChange={field.onChange}
                            onBlur={field.onBlur}
                            aria-invalid={fieldState.invalid}
                            aria-describedby={
                              fieldState.error ? `register-${name}-error` : undefined
                            }
                          />
                          <FormError
                            id={`register-${name}-error`}
                            message={fieldState.error?.message}
                          />
                        </Field>
                      )}
                    />
                  ))}
                </FieldSet>
              ) : null}

              {selectedRoles.includes("brand") ? (
                <FieldSet className={styles.profileDetails}>
                  <FieldLegend variant="label">{trans("auth.register.brandDetails")}</FieldLegend>
                  {(["brandName", "brandIndustry", "brandDescription"] as const).map((name) => (
                    <Controller
                      key={name}
                      control={form.control}
                      name={name}
                      render={({ field, fieldState }) => (
                        <Field className={authForm.field}>
                          <FieldLabel htmlFor={`register-${name}`}>
                            {trans(`auth.register.${name}`)}
                            {name === "brandName" ? <RequiredMark /> : null}
                          </FieldLabel>
                          <Input
                            id={`register-${name}`}
                            name={field.name}
                            value={field.value}
                            onChange={field.onChange}
                            onBlur={field.onBlur}
                            aria-invalid={fieldState.invalid}
                            aria-describedby={
                              fieldState.error ? `register-${name}-error` : undefined
                            }
                          />
                          <FormError
                            id={`register-${name}-error`}
                            message={fieldState.error?.message}
                          />
                        </Field>
                      )}
                    />
                  ))}
                </FieldSet>
              ) : null}

              <Controller
                control={form.control}
                name="email"
                render={({ field, fieldState }) => (
                  <Field className={authForm.field}>
                    <FieldLabel htmlFor="register-email" className={authForm.label}>
                      {trans("auth.fields.workEmail")}
                      <RequiredMark />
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
                  <Field className={authForm.field}>
                    <FieldLabel htmlFor="register-password" className={authForm.label}>
                      {trans("auth.fields.password")}
                      <RequiredMark />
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
                  <div className={common.stackSmall}>
                    <Field orientation="horizontal" className={styles.terms}>
                      <Checkbox
                        id="register-terms"
                        checked={field.value}
                        onCheckedChange={(checked) => field.onChange(checked === true)}
                        onBlur={field.onBlur}
                        aria-invalid={fieldState.invalid}
                        aria-describedby={fieldState.error ? "register-terms-error" : undefined}
                        className={styles.termsCheckbox}
                      />
                      <FieldLabel
                        htmlFor="register-terms"
                        className={styles.termsLabel}
                      >
                        {trans("auth.register.terms")}
                      </FieldLabel>
                    </Field>
                    <FormError id="register-terms-error" message={fieldState.error?.message} />
                  </div>
                )}
              />

              {register.error ? (
                <Alert variant="destructive" className={authForm.formError}>
                  <CircleAlert />
                  <AlertDescription>{register.error.message}</AlertDescription>
                </Alert>
              ) : null}

              <Button
                type="submit"
                size="lg"
                disabled={register.isLoading}
                className={authForm.submit}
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

      <p className={authForm.switchLine}>
        <Trans
          k="auth.register.haveAccount"
          values={{
            link: (text) => (
              <Link to={paths.login} className={common.link}>
                {text}
              </Link>
            ),
          }}
        />
      </p>
    </AuthLayout>
  );
};

export { RegisterPage as Component };
