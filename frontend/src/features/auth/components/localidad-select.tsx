import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { LOCALIDADES_NOMBRES } from "@/lib/bogota";

interface LocalidadSelectProps {
  value?: string;
  onChange: (localidad: string) => void;
  onBlur?: () => void;
  id?: string;
  disabled?: boolean;
  "aria-invalid"?: boolean;
  "aria-describedby"?: string;
}

/** Lista de localidades de Bogotá. Cada una tiene un punto de referencia que hace de ubicación aproximada. */
export function LocalidadSelect({ value, onChange, onBlur, disabled, ...aria }: LocalidadSelectProps) {
  return (
    <Select value={value || undefined} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger onBlur={onBlur} {...aria}>
        <SelectValue placeholder="Seleccione una localidad" />
      </SelectTrigger>
      <SelectContent>
        {LOCALIDADES_NOMBRES.map((l) => (
          <SelectItem key={l} value={l}>
            {l}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
