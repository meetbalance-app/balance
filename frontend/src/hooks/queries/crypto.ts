import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useCryptoWallets() {
  return useQuery({ queryKey: ["crypto-wallets"], queryFn: () => api.crypto.list() });
}

export function useCreateCryptoWallet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.crypto.create,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["crypto-wallets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useUpdateCryptoWallet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: Parameters<typeof api.crypto.update>[1] }) =>
      api.crypto.update(id, body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["crypto-wallets"] });
      // Switching a wallet on or off moves net worth, which the page's share divides by (INV-3).
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useDeleteCryptoWallet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.crypto.delete,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["crypto-wallets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}

export function useSyncCryptoWallet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: api.crypto.sync,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["crypto-wallets"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
}
