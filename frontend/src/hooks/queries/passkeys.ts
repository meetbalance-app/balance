import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { authApi } from "@/lib/api";

/** The passkeys registered for this account (#1084) — Settings → App lock lists them. */
export function usePasskeys(enabled = true) {
  return useQuery({
    queryKey: ["passkeys"],
    queryFn: () => authApi.webauthnListCredentials(),
    staleTime: 60_000,
    enabled,
  });
}

/** One passkey, behind the password and the current code (#1759). */
export function useDeletePasskey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; currentPassword: string; totpCode: string }) =>
      authApi.webauthnDeleteCredential(v.id, v.currentPassword, v.totpCode),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["passkeys"] });
    },
  });
}
