import {
  CircleAlert,
  FileQuestion,
  Lock,
  RefreshCw,
  ServerCrash,
  ShieldX,
  WifiOff,
  type LucideIcon,
} from "lucide-react";
import { useRouteError } from "react-router-dom";

import { paths } from "@/app/paths";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";
import { type AppErrorKind, normalizeError } from "@/services/apiError";

const icons: Record<AppErrorKind, LucideIcon> = {
  network: WifiOff,
  unauthorized: Lock,
  forbidden: ShieldX,
  "not-found": FileQuestion,
  validation: CircleAlert,
  server: ServerCrash,
  "chunk-load": RefreshCw,
  unknown: CircleAlert,
};

type ErrorScreenProps = {
  /** Anything thrown: an axios error, an `AppError` from `useApi`, a route error, or a plain Error. */
  error: unknown;
  /** Shown as a "Try again" button when provided. Chunk-load errors always offer a reload. */
  onRetry?: () => void;
  /** Override the default title/message for this kind of error. */
  title?: string;
  message?: string;
  /** Centre the card in the full viewport instead of the surrounding layout. */
  fullPage?: boolean;
  className?: string;
};

function isAppError(error: unknown) {
  return Boolean(error && typeof error === "object" && "kind" in error && "title" in error);
}

export function ErrorScreen({
  error,
  onRetry,
  title,
  message,
  fullPage,
  className,
}: ErrorScreenProps) {
  const appError = isAppError(error)
    ? (error as ReturnType<typeof normalizeError>)
    : normalizeError(error);
  const Icon = icons[appError.kind];
  const retry = appError.kind === "chunk-load" ? () => window.location.reload() : onRetry;

  return (
    <div
      role="alert"
      className={cn(
        "flex items-center justify-center p-4",
        fullPage ? "min-h-svh" : "min-h-80",
        className,
      )}
    >
      <Card className="w-full max-w-md text-center">
        <CardHeader className="justify-items-center">
          <div className="mb-2 flex size-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
            <Icon className="size-6" aria-hidden />
          </div>
          <CardTitle className="text-lg">{title ?? appError.title}</CardTitle>
          <CardDescription>{message ?? appError.message}</CardDescription>
        </CardHeader>
        {appError.status ? (
          <CardContent className="text-xs text-muted-foreground">
            {trans("errors.errorCode", { status: appError.status })}
          </CardContent>
        ) : null}
        <CardFooter className="justify-center gap-2 border-t bg-muted/50 py-3">
          {retry ? (
            <Button onClick={retry}>
              <RefreshCw />
              {appError.kind === "chunk-load" ? trans("errors.reload") : trans("errors.tryAgain")}
            </Button>
          ) : null}
          <Button variant="outline" asChild>
            <a href={appError.kind === "unauthorized" ? paths.login : paths.dashboard.home}>
              {appError.kind === "unauthorized"
                ? trans("errors.goToLogin")
                : trans("errors.goHome")}
            </a>
          </Button>
        </CardFooter>
      </Card>
    </div>
  );
}

// Used as a route `errorElement`: catches render errors, failed lazy imports and 404s.
export function RouteErrorScreen() {
  const error = useRouteError();
  return <ErrorScreen error={error} />;
}

export function RouteErrorScreenFullPage() {
  const error = useRouteError();
  return <ErrorScreen error={error} fullPage />;
}
