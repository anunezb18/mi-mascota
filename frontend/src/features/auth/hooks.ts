import { useMutation, useQueryClient } from "@tanstack/react-query";

import { queryKeys } from "@/lib/query-keys";
import type { ActualizarCuentaPayload, CambiarContrasenaPayload, UbicacionPayload } from "@/types";

import { ME_QUERY_KEY } from "./auth-context";
import { usuariosService } from "./services/usuarios.service";

export function useActualizarCuenta() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: ActualizarCuentaPayload) => usuariosService.actualizarCuenta(payload),
    onSuccess: (usuario) => queryClient.setQueryData(ME_QUERY_KEY, usuario),
  });
}

/** Guarda (payload) o quita (null) la ubicación del adoptante y recalcula sus recomendaciones. */
export function useGuardarUbicacion() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: UbicacionPayload | null) =>
      payload ? usuariosService.guardarUbicacion(payload) : usuariosService.quitarUbicacion(),
    onSuccess: (usuario) => {
      queryClient.setQueryData(ME_QUERY_KEY, usuario);
      queryClient.invalidateQueries({ queryKey: queryKeys.recomendaciones.all });
    },
  });
}

export function useCambiarContrasena() {
  return useMutation({
    mutationFn: (payload: CambiarContrasenaPayload) => usuariosService.cambiarContrasena(payload),
  });
}
