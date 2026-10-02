import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { trans } from "@/i18n";
import { cn } from "@/lib/utils";

type PagePlaceholderProps = {
  title: string;
  description: string;
  className?: string;
};

export function PagePlaceholder({ title, description, className }: PagePlaceholderProps) {
  return (
    <Card className={cn("p-2 sm:p-6", className)}>
      <CardHeader className="gap-3">
        <Badge variant="secondary" className="w-fit">
          {trans("common.placeholderBadge")}
        </Badge>
        <CardTitle className="font-heading text-3xl font-bold tracking-tight sm:text-5xl">
          <h1>{title}</h1>
        </CardTitle>
        <CardDescription className="max-w-2xl text-base">{description}</CardDescription>
      </CardHeader>
    </Card>
  );
}
