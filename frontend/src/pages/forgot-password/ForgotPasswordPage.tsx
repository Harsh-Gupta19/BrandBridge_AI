import { Link } from "react-router-dom";

import { paths } from "@/app/paths";
import { AuthLayout } from "@/components/auth/AuthLayout";
import authForm from "@/components/auth/AuthForm.module.scss";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Trans, trans } from "@/i18n";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./ForgotPasswordPage.module.scss";

export function ForgotPasswordPage() {
  return (
    <AuthLayout className={styles.root}>
      <Card className={styles.card}>
        <CardHeader className={authForm.header}>
          <CardTitle className={authForm.title}>
            <h1>{trans("auth.forgotPassword.title")}</h1>
          </CardTitle>
          <CardDescription className={mergeClassProp(authForm.subtitle, styles.subtitle)}>
            {trans("auth.forgotPassword.subtitle")}
          </CardDescription>
        </CardHeader>
      </Card>
      <p className={authForm.switchLine}>
        <Trans
          k="auth.forgotPassword.backToLogin"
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
}

export { ForgotPasswordPage as Component };
