import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { AuthLayout } from "@/components/auth/AuthLayout";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Trans, trans } from "@/i18n";

import styles from "./ForgotPasswordPage.module.scss";

export function ForgotPasswordPage() {
  return (
    <AuthLayout className={styles.root}>
      <Card className="w-full max-w-sm rounded-2xl shadow-sm [--card-spacing:--spacing(7)]">
        <CardHeader className="gap-2">
          <CardTitle className="text-[1.625rem] font-bold tracking-tight">
            <h1>{trans("auth.forgotPassword.title")}</h1>
          </CardTitle>
          <CardDescription className="text-[15px] leading-relaxed">
            {trans("auth.forgotPassword.subtitle")}
          </CardDescription>
        </CardHeader>
      </Card>
      <p className="text-[15px] text-muted-foreground">
        <Trans
          k="auth.forgotPassword.backToLogin"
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

export { ForgotPasswordPage as Component };
