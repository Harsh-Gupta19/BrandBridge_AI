import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowRight, CircleAlert } from "lucide-react";
import { useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
import { Link, useLocation } from "react-router-dom";
import { z as zod } from "zod";

import { paths } from "@/app/paths";
import { FormError } from "@/components/FormError";
import { AuthLayout } from "@/components/auth/AuthLayout";
import { EmailInput } from "@/components/auth/EmailInput";
import { PasswordInput } from "@/components/auth/PasswordInput";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Spinner } from "@/components/ui/spinner";
import { homePathFor } from "@/features/auth/homePath";
import { useAuthStore } from "@/features/auth/authStore";
import { useApi } from "@/hooks/useApi";
import { useAppNavigate } from "@/hooks/useAppNavigate";
import { Trans, trans } from "@/i18n";
import { authService } from "@/services/Auth/authService";
import { focusFirstInvalid } from "@/utils/focusFirstInvalid";

import styles from "./LoginPage.module.scss";

const createLoginFormSchema = () => {
  return zod.object({
    email: zod
      .string()
      .trim()
      .toLowerCase()
      .min(1, trans("auth.validation.emailRequired"))
      .email(trans("auth.validation.emailInvalid")),
    password: zod.string().min(1, trans("auth.validation.passwordRequired")),
    remember: zod.boolean(),
  });
};

type LoginFormValues = zod.infer<ReturnType<typeof createLoginFormSchema>>;

export const LoginPage = () => {
  const location = useLocation();
  const formRef = useRef<HTMLFormElement>(null);
  const { navigateTo } = useAppNavigate();
  const signIn = useAuthStore((state) => state.signIn);

  const schema = useMemo(createLoginFormSchema, []);
  const form = useForm<LoginFormValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { email: "", password: "", remember: true },
  });

  const login = useApi(authService.login, {
    onError: (error) => {
      const fields: Record<string, keyof LoginFormValues> = { email: "email", password: "password" };
      if (error.status === 409) form.setError("email", { message: error.message });
      for (const [key, message] of Object.entries(error.fieldErrors ?? {})) {
        if (fields[key]) form.setError(fields[key], { message });
      }
      focusFirstInvalid(formRef.current);
    },
  });

  const onSubmit = form.handleSubmit(
    async (values) => {
      const session = await login.execute(values);
      if (!session) return;
      signIn(session);
      const from = location.state?.from;
      const destination =
        typeof from?.pathname === "string" &&
        from.pathname.startsWith("/") &&
        !from.pathname.startsWith("//")
          ? `${from.pathname}${from.search ?? ""}${from.hash ?? ""}`
          : homePathFor(session.user);
      navigateTo(destination, { replace: true });
    },
    () => focusFirstInvalid(formRef.current),
  );

  return (
    <AuthLayout className={styles.root}>
      <Card className="w-full max-w-sm gap-7 rounded-2xl shadow-sm [--card-spacing:--spacing(6)] sm:[--card-spacing:--spacing(7)]">
        <CardHeader className="gap-2">
          <CardTitle className="text-[1.625rem] font-bold tracking-tight">
            <h1>{trans("auth.login.title")}</h1>
          </CardTitle>
          <CardDescription className="text-[15px]">{trans("auth.login.subtitle")}</CardDescription>
        </CardHeader>

        <CardContent>
          <form ref={formRef} noValidate onSubmit={onSubmit}>
            <FieldGroup className="gap-6">
              <Controller
                control={form.control}
                name="email"
                render={({ field, fieldState }) => (
                  <Field className="gap-2">
                    <FieldLabel htmlFor="login-email" className="font-semibold">
                      {trans("auth.fields.email")}
                    </FieldLabel>
                    <EmailInput
                      id="login-email"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      autoComplete="email"
                      placeholder={trans("auth.fields.emailPlaceholder")}
                      aria-invalid={fieldState.invalid}
                      aria-describedby={fieldState.error ? "login-email-error" : undefined}
                    />
                    <FormError id="login-email-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />

              <Controller
                control={form.control}
                name="password"
                render={({ field, fieldState }) => (
                  <Field className="gap-2">
                    <FieldLabel htmlFor="login-password" className="font-semibold">
                      {trans("auth.fields.password")}
                    </FieldLabel>
                    <PasswordInput
                      id="login-password"
                      name={field.name}
                      value={field.value}
                      onChange={field.onChange}
                      onBlur={field.onBlur}
                      autoComplete="current-password"
                      placeholder={trans("auth.fields.passwordPlaceholder")}
                      aria-invalid={fieldState.invalid}
                      aria-describedby={fieldState.error ? "login-password-error" : undefined}
                    />
                    <FormError id="login-password-error" message={fieldState.error?.message} />
                  </Field>
                )}
              />

              <div className="-mt-2 flex items-center justify-between gap-4">
                <Controller
                  control={form.control}
                  name="remember"
                  render={({ field }) => (
                    <Field orientation="horizontal" className="w-auto gap-2.5">
                      <Checkbox
                        id="login-remember"
                        checked={field.value}
                        onCheckedChange={(checked) => field.onChange(checked === true)}
                        onBlur={field.onBlur}
                      />
                      <FieldLabel
                        htmlFor="login-remember"
                        className="font-normal text-muted-foreground"
                      >
                        {trans("auth.login.rememberMe")}
                      </FieldLabel>
                    </Field>
                  )}
                />
                <Link
                  to={paths.forgotPassword}
                  className="shrink-0 text-sm font-semibold text-primary hover:underline"
                >
                  {trans("auth.login.forgotPassword")}
                </Link>
              </div>

              {login.error ? (
                <Alert variant="destructive" className="border-destructive/30 bg-destructive/5">
                  <CircleAlert />
                  <AlertDescription>{login.error.message}</AlertDescription>
                </Alert>
              ) : null}

              <Button
                type="submit"
                size="lg"
                disabled={login.isLoading}
                className="h-11 w-full text-base font-bold"
              >
                {login.isLoading ? (
                  <>
                    <Spinner />
                    {trans("auth.login.submitting")}
                  </>
                ) : (
                  <>
                    {trans("auth.login.submit")}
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
          k="auth.login.noAccount"
          values={{
            link: (text) => (
              <Link to={paths.register} className="font-semibold text-primary hover:underline">
                {text}
              </Link>
            ),
          }}
        />
      </p>
    </AuthLayout>
  );
};

export { LoginPage as Component };
