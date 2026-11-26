import { useMemo, useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/useApi";
import { trans } from "@/i18n";
import { creatorService } from "@/services/Creators/creatorService";
import type { InsightPost } from "@/types/contentInsights";
import type { Taxonomy } from "@/types/taxonomy";

import styles from "./ContentInsightsPage.module.scss";

const NONE = "__none";
// The model's "can't tell" bucket is not a topic a creator can pick.
const NOT_PICKABLE = new Set(["unclear"]);

/** "Fix topic": category → subcategory pickers from GET /taxonomy; saves one fix for this post. */
export function FixTopicDialog({
  post,
  taxonomy,
  onClose,
  onSaved,
}: {
  post: InsightPost | null;
  taxonomy: Taxonomy | undefined;
  onClose: () => void;
  onSaved: (updated: InsightPost) => void;
}) {
  const [category, setCategory] = useState<string>("");
  const [subcategory, setSubcategory] = useState<string>(NONE);
  const [forItem, setForItem] = useState<string | null>(null);
  // Start from the post's current topic each time the dialog opens for a post.
  if (post && forItem !== post.item_id) {
    setForItem(post.item_id);
    setCategory(
      post.topic.category && !NOT_PICKABLE.has(post.topic.category) ? post.topic.category : "",
    );
    setSubcategory(post.topic.subcategory ?? NONE);
  }

  const categories = useMemo(
    () =>
      (taxonomy?.terms ?? [])
        .filter((t) => t.kind === "category" && t.selectable && !NOT_PICKABLE.has(t.term_id))
        .sort((a, b) => a.sort_order - b.sort_order),
    [taxonomy],
  );
  const subcategories = useMemo(
    () =>
      (taxonomy?.terms ?? [])
        .filter((t) => t.kind === "subcategory" && t.selectable && t.parent_id === category)
        .sort((a, b) => a.sort_order - b.sort_order),
    [taxonomy, category],
  );

  const save = useApi(
    (signal, itemId: string) =>
      creatorService.fixTopic(signal, itemId, {
        category,
        subcategory: subcategory === NONE ? null : subcategory,
      }),
    {
      onSuccess: (updated) => {
        toast.success(trans("contentInsights.fix.saved"));
        onSaved(updated);
      },
    },
  );

  return (
    <Dialog open={post !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{trans("contentInsights.fix.title")}</DialogTitle>
          <DialogDescription>{trans("contentInsights.fix.description")}</DialogDescription>
        </DialogHeader>
        {post && <p className={styles.fixCaption}>{post.caption_excerpt}</p>}
        <Field>
          <FieldLabel htmlFor="fix-category">{trans("contentInsights.fix.category")}</FieldLabel>
          <Select
            value={category}
            onValueChange={(value) => {
              setCategory(value);
              setSubcategory(NONE);
            }}
          >
            <SelectTrigger id="fix-category" className={styles.select}>
              <SelectValue placeholder={trans("contentInsights.fix.choose")} />
            </SelectTrigger>
            <SelectContent>
              {categories.map((term) => (
                <SelectItem key={term.term_id} value={term.term_id}>
                  {term.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <Field>
          <FieldLabel htmlFor="fix-subcategory">
            {trans("contentInsights.fix.subcategory")}
          </FieldLabel>
          <Select value={subcategory} onValueChange={setSubcategory} disabled={!category}>
            <SelectTrigger id="fix-subcategory" className={styles.select}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={NONE}>{trans("contentInsights.fix.noSubcategory")}</SelectItem>
              {subcategories.map((term) => (
                <SelectItem key={term.term_id} value={term.term_id}>
                  {term.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <p className={styles.hint}>{trans("contentInsights.fix.note")}</p>
        {save.error && (
          <Alert variant="destructive">
            <AlertDescription>{trans("contentInsights.fix.failed")}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {trans("contentInsights.fix.cancel")}
          </Button>
          <Button
            type="button"
            disabled={!category || save.isLoading || !post}
            onClick={() => post && void save.execute(post.item_id)}
          >
            {save.isLoading && <Spinner aria-hidden />}
            {trans("contentInsights.fix.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
