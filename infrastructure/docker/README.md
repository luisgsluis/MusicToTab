# Docker

Los Dockerfiles viven junto a cada servicio (`apps/api/Dockerfile`,
`services/worker-preprocess/Dockerfile`) porque el contexto de build es la raíz del workspace.
La composición local está en [docker-compose.yml](../../docker-compose.yml).
