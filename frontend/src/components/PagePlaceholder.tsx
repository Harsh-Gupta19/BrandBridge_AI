import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { trans } from "@/i18n";
import { mergeClassProp } from "@/utils/mergeClassProp";

import styles from "./PagePlaceholder.module.scss";

type PagePlaceholderProps = {
  title: string;
  description: string;
  className?: string;
};

export function PagePlaceholder({ title, description, className }: PagePlaceholderProps) {
  return (
    <Card className={mergeClassProp(styles.root, className)}>
      <CardHeader className={styles.header}>
        <Badge variant="secondary" className={styles.badge}>
          {trans("common.placeholderBadge")}
        </Badge>
        <CardTitle className={styles.title}>
          <h1>{title}</h1>
        </CardTitle>
        <CardDescription className={styles.description}>{description}</CardDescription>
      </CardHeader>
    </Card>
  );
}
