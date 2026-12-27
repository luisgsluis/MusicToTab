"""Adaptador del modelo Python v1 para la reconciliación periódica."""

from function_app import reconcile


async def main(timer):
    return await reconcile(timer)
