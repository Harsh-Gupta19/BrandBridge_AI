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
import { cn } from "@/lib/utils";
import { formatCurrency } from "@/utils/formatCurrency";

import type { RatesFormValues } from "./ratesForm";
import { parseAmount } from "./ratesForm";

type RateTableProps = {
  control: Control<RatesFormValues>;
  /** Indexes into `rates` shown in this table. */
  indexes: number[];
  icon: ReactNode;
  title: string;
  description: string;
  badge?: ReactNode;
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
  floor,
}: RateTableProps) {
  const rates = useWatch({ control, name: "rates" });

  return (
    <Card className="gap-0 pb-0 [--card-spacing:--spacing(5)]">
      <CardHeader className="border-b">
        <CardTitle className="flex items-center gap-3 text-base">
          {icon}
          {title}
        </CardTitle>
        <CardDescription>{description}</CardDescription>
        {badge ? <CardAction>{badge}</CardAction> : null}
      </CardHeader>
      <Table>
        <TableHeader>
          <TableRow className="text-xs">
            <TableHead className="w-14 pl-5">{trans("creatorSetup.rates.table.offer")}</TableHead>
            <TableHead>{trans("creatorSetup.rates.table.format")}</TableHead>
            <TableHead className="w-40">{trans("creatorSetup.rates.table.rate")}</TableHead>
            <TableHead className="w-24">{trans("creatorSetup.rates.table.negotiable")}</TableHead>
            <TableHead className="w-36 pr-5">{trans("creatorSetup.rates.table.usage")}</TableHead>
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
                className={cn(!row.offered && "text-muted-foreground")}
              >
                <TableCell className="pl-5 align-top">
                  <Controller
                    control={control}
                    name={`rates.${index}.offered`}
                    render={({ field }) => (
                      <Checkbox
                        checked={field.value}
                        onCheckedChange={(next) => field.onChange(next === true)}
                        aria-label={trans("creatorSetup.rates.offerFormat", { format: label })}
                        className="mt-1"
                      />
                    )}
                  />
                </TableCell>
                <TableCell className="align-top whitespace-normal">
                  <p className={cn("font-medium", row.offered && "text-foreground")}>{label}</p>
                  {info ? (
                    <p className="text-xs text-muted-foreground">{trans(info.hintKey)}</p>
                  ) : null}
                </TableCell>
                <TableCell className="align-top whitespace-normal">
                  <Controller
                    control={control}
                    name={`rates.${index}.rate_amount`}
                    render={({ field, fieldState }) => {
                      const id = `rate-${index}`;
                      return (
                        <div className="grid gap-1">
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
                            <p className="flex items-center gap-1 text-xs text-warning">
                              <TriangleAlert className="size-3.5" aria-hidden />
                              {trans("creatorSetup.rates.belowFloor", {
                                amount: formatCurrency(floor),
                              })}
                            </p>
                          ) : null}
                          <FormError
                            id={`${id}-error`}
                            message={fieldState.error?.message}
                            className="text-xs"
                          />
                        </div>
                      );
                    }}
                  />
                </TableCell>
                <TableCell className="align-top">
                  <Controller
                    control={control}
                    name={`rates.${index}.is_negotiable`}
                    render={({ field }) => (
                      <Switch
                        checked={row.offered && field.value}
                        onCheckedChange={field.onChange}
                        disabled={!row.offered}
                        aria-label={trans("creatorSetup.rates.negotiableFormat", { format: label })}
                        className="mt-1.5 data-checked:bg-success"
                      />
                    )}
                  />
                </TableCell>
                <TableCell className="pr-5 align-top">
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
                            className="w-full"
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
                    <span aria-hidden className="inline-block pt-1.5">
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
