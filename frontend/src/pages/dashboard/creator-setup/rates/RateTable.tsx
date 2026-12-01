import { TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { type Control, Controller, useWatch } from "react-hook-form";

import { FormError } from "@/components/FormError";
import { Card, CardAction, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@/components/ui/input-group";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { rateFormatInfo, rateLabel, USAGE_OPTIONS } from "@/features/creators/setup/catalog";
import { trans } from "@/i18n";
import { formatCurrency } from "@/utils/formatCurrency";
import common from "@/common.module.scss";
import { mergeClassProp } from "@/utils/mergeClassProp";

import type { RatesFormValues } from "./ratesForm";
import { parseAmount } from "./ratesForm";

import styles from "./RateTable.module.scss";

type RateTableProps = {
  control: Control<RatesFormValues>;
  /** Indexes into `rates` shown in this table. */
  indexes: number[];
  icon: ReactNode;
  title: string;
  description: string;
  badge?: ReactNode;
  /** A platform that is not connected: its saved rates still count, so they stay editable,
   * greyed out under a note (and next to a Connect button, `action`). */
  muted?: boolean;
  note?: string;
  action?: ReactNode;
  floor: number | null;
};

// One platform's price list: offer on/off, rate, negotiable and usage per format.
export function RateTable({
  control,
  indexes,
  icon,
  title,
  description,
  badge,
  muted = false,
  note,
  action,
  floor,
}: RateTableProps) {
  const rates = useWatch({ control, name: "rates" });

  return (
    <Card className={mergeClassProp(common.cardCompact, styles.root, muted && styles.rootMuted)}>
      <CardHeader className={styles.header}>
        <CardTitle className={styles.title}>
          {icon}
          {title}
          {muted ? badge : null}
        </CardTitle>
        <CardDescription>{description}</CardDescription>
        {note ? <p className={styles.mutedNote}>{note}</p> : null}
        {action ? <CardAction>{action}</CardAction> : !muted && badge ? <CardAction>{badge}</CardAction> : null}
      </CardHeader>
      <Table>
        <TableHeader>
          <TableRow className={styles.headRow}>
            <TableHead className={styles.offerColumn}>{trans("creatorSetup.rates.table.offer")}</TableHead>
            <TableHead>{trans("creatorSetup.rates.table.format")}</TableHead>
            <TableHead className={styles.rateColumn}>{trans("creatorSetup.rates.table.rate")}</TableHead>
            <TableHead className={styles.negotiableColumn}>{trans("creatorSetup.rates.table.negotiable")}</TableHead>
            <TableHead className={styles.usageColumn}>{trans("creatorSetup.rates.table.usage")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {indexes.map((index) => {
            const row = rates[index];
            const label = rateLabel(row);
            const info = rateFormatInfo(row.format);
            const belowFloor =
              row.offered && floor != null && row.rate_amount != null && row.rate_amount < floor;
            return (
              <TableRow
                key={`${row.format}-${row.label ?? ""}`}
                className={mergeClassProp(!row.offered && styles.rowOff)}
              >
                <TableCell className={styles.offerCell}>
                  <Controller
                    control={control}
                    name={`rates.${index}.offered`}
                    render={({ field }) => (
                      <Checkbox
                        checked={field.value}
                        onCheckedChange={(next) => field.onChange(next === true)}
                        aria-label={trans("creatorSetup.rates.offerFormat", { format: label })}
                        className={styles.offerCheckbox}
                      />
                    )}
                  />
                </TableCell>
                <TableCell className={styles.wrapCell}>
                  <p className={mergeClassProp(styles.formatName, row.offered && styles.formatNameOffered)}>
                    {label}
                  </p>
                  {info ? (
                    <p className={common.hint}>{trans(info.hintKey)}</p>
                  ) : null}
                </TableCell>
                <TableCell className={styles.wrapCell}>
                  <Controller
                    control={control}
                    name={`rates.${index}.rate_amount`}
                    render={({ field, fieldState }) => {
                      const id = `rate-${index}`;
                      return (
                        <div className={common.stackTight}>
                          <InputGroup>
                            <InputGroupAddon>
                              <InputGroupText>₹</InputGroupText>
                            </InputGroupAddon>
                            <InputGroupInput
                              id={id}
                              inputMode="numeric"
                              name={field.name}
                              value={row.offered ? (field.value ?? "") : ""}
                              onChange={(event) => field.onChange(parseAmount(event.target.value))}
                              onBlur={field.onBlur}
                              disabled={!row.offered}
                              placeholder={
                                row.offered ? "" : trans("creatorSetup.rates.notOffered")
                              }
                              aria-label={trans("creatorSetup.rates.rateFor", { format: label })}
                              aria-invalid={fieldState.invalid || undefined}
                              aria-describedby={`${id}-error`}
                            />
                          </InputGroup>
                          {belowFloor && floor != null ? (
                            <p className={styles.belowFloor}>
                              <TriangleAlert className={common.iconSmall} aria-hidden />
                              {trans("creatorSetup.rates.belowFloor", {
                                amount: formatCurrency(floor),
                              })}
                            </p>
                          ) : null}
                          <FormError
                            id={`${id}-error`}
                            message={fieldState.error?.message}
                            className={styles.rateError}
                          />
                        </div>
                      );
                    }}
                  />
                </TableCell>
                <TableCell className={styles.topCell}>
                  <Controller
                    control={control}
                    name={`rates.${index}.is_negotiable`}
                    render={({ field }) => (
                      <Switch
                        checked={row.offered && field.value}
                        onCheckedChange={field.onChange}
                        disabled={!row.offered}
                        aria-label={trans("creatorSetup.rates.negotiableFormat", { format: label })}
                        className={mergeClassProp(common.successSwitch, styles.negotiableSwitch)}
                      />
                    )}
                  />
                </TableCell>
                <TableCell className={styles.usageCell}>
                  {row.offered ? (
                    <Controller
                      control={control}
                      name={`rates.${index}.usage_days`}
                      render={({ field }) => (
                        <Select
                          value={field.value != null ? String(field.value) : ""}
                          onValueChange={(value) => field.onChange(Number(value))}
                        >
                          <SelectTrigger
                            className={common.fullWidth}
                            aria-label={trans("creatorSetup.rates.usageFor", { format: label })}
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {USAGE_OPTIONS.map((option) => (
                              <SelectItem key={option.days} value={String(option.days)}>
                                {trans(option.labelKey)}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      )}
                    />
                  ) : (
                    <span aria-hidden className={styles.notOffered}>
                      —
                    </span>
                  )}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Card>
  );
}
