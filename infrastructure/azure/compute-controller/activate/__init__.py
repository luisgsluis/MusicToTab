"""Adaptador del modelo Python v1 para el endpoint de activación."""

from function_app import activate


async def main(request):
    return await activate(request)
