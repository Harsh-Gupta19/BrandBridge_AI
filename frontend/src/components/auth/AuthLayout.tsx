import type { ReactNode } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

import { AuthPanel } from "./AuthPanel";

interface AuthLayoutProps {
  children: ReactNode;
  className?: string;
}

// Split screen for login / register / password reset: form on the left, brand panel on the right (lg+).
export const AuthLayout = ({ children, className }: AuthLayoutProps) => {
  return (
    <div className={cn("grid min-h-svh bg-background lg:grid-cols-2", className)}>
      <div className="flex min-w-0 flex-col px-5 py-6 sm:px-10 lg:px-20 lg:py-8">
        <BrandLogo />
        <main className="flex flex-1 flex-col items-center justify-center gap-6 py-8">
          {children}
        </main>
        <footer className="text-xs text-muted-foreground">{trans("common.footer")}</footer>
      </div>
      <AuthPanel />
    </div>
  );
};
