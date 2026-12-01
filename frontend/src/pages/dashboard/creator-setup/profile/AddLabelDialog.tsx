import { useState } from "react";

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
import { trans } from "@/i18n";

import styles from "./CreatorModelSummary.module.scss";

/** "Add category": a taxonomy category the creator says their posts are about. It also goes
 * into "What you create about". */
export function AddLabelDialog({
  open,
  options,
  saving,
  failed,
  onClose,
  onAdd,
}: {
  open: boolean;
  /** Terms that can still be added (id and display name), in display order. */
  options: { id: string; name: string }[];
  saving: boolean;
  failed: boolean;
  onClose: () => void;
  onAdd: (id: string) => void;
}) {
  const [picked, setPicked] = useState("");
  const [wasOpen, setWasOpen] = useState(false);
  // Start empty each time the dialog opens.
  if (open !== wasOpen) {
    setWasOpen(open);
    setPicked("");
  }
  const id = "add-category";

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{trans("creatorModelSummary.edit.categoryTitle")}</DialogTitle>
          <DialogDescription>{trans("creatorModelSummary.edit.categoryDescription")}</DialogDescription>
        </DialogHeader>
        <Field>
          <FieldLabel htmlFor={id}>{trans("creatorModelSummary.edit.category")}</FieldLabel>
          <Select value={picked} onValueChange={setPicked}>
            <SelectTrigger id={id} className={styles.select}>
              <SelectValue placeholder={trans("creatorModelSummary.edit.choose")} />
            </SelectTrigger>
            <SelectContent>
              {options.map((option) => (
                <SelectItem key={option.id} value={option.id}>
                  {option.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        {failed && (
          <Alert variant="destructive">
            <AlertDescription>{trans("creatorModelSummary.edit.failed")}</AlertDescription>
          </Alert>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            {trans("creatorModelSummary.edit.cancel")}
          </Button>
          <Button type="button" disabled={!picked || saving} onClick={() => onAdd(picked)}>
            {saving && <Spinner aria-hidden />}
            {trans("creatorModelSummary.edit.add")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
