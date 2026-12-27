import * as React from "react";

/** One choice among a few short ones, all in sight. Native radios: arrows move and choose. */
export function Segmented<T extends string | number>({
  legend,
  legendHidden = false,
  name,
  options,
  value,
  onChange,
}: {
  legend: React.ReactNode;
  /** The choices say enough to whoever sees them. */
  legendHidden?: boolean;
  name: string;
  options: ReadonlyArray<{ value: T; label: React.ReactNode }>;
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className="min-w-0">
      <legend className={legendHidden ? "sr-only" : "mb-1.5 text-[14px] font-medium"}>{legend}</legend>
      <div className="inline-flex gap-1 rounded-full bg-muted p-1">
        {options.map((option) => (
          <label key={option.value} className="relative">
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              onChange={() => onChange(option.value)}
              className="peer absolute inset-0 size-full cursor-pointer opacity-0"
            />
            <span className="flex h-7 min-w-10 items-center justify-center rounded-full px-3 text-[14px] font-medium text-muted-foreground transition-colors duration-150 peer-checked:bg-surface peer-checked:text-foreground peer-checked:ring-1 peer-checked:ring-input peer-focus-visible:ring-2 peer-focus-visible:ring-ring max-md:h-10 max-md:min-w-12">
              {option.label}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
