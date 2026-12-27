targetScope = 'subscription'

@description('Región principal. Spain Central concentra la plataforma y dispone de cuota NCASv3_T4 para esta suscripción.')
param location string = 'spaincentral'

@secure()
@minLength(24)
param postgresqlAdminPassword string

@secure()
@minLength(32)
param jwtSecret string

@secure()
@minLength(24)
param computeControlToken string

@secure()
@minLength(8)
@description('Token de Hugging Face con acceso aceptado a MuScriptor. Sólo se guarda en Key Vault.')
param huggingFaceToken string

@description('Clave pública SSH de aprovisionamiento. La NSG no permite SSH entrante.')
param sshPublicKey string

@description('Usuario administrativo de la VM GPU; sólo se admite autenticación mediante clave SSH.')
param gpuAdminUsername string = 'mttadmin'

@description('Despliega la VM T4. Mantener false hasta disponer de cuota NCASv3_T4.')
param deployGpuVm bool = false

@description('ID opcional de una versión generalizada de Compute Gallery. Vacío usa Ubuntu HPC y customData para el primer aprovisionamiento.')
param gpuImageId string = ''

@description('Tag de imagen inicial de la API en ACR.')
param apiImageTag string = 'bootstrap'

@description('Tag de imagen inicial de la web en ACR.')
param webImageTag string = 'bootstrap'

@description('Tag de imagen del controlador elástico en ACR.')
param controllerImageTag string = 'bootstrap'

@description('Tag de imagen inicial del worker GPU en ACR.')
param workerImageTag string = 'bootstrap'

@description('Tag de imagen inicial de MuScriptor GPU en ACR.')
param muscriptorImageTag string = 'bootstrap'

@description('Tag de la imagen GPU exclusiva de separación.')
param separationImageTag string = 'bootstrap'

@description('Tag de la imagen ligera del puente de MuScriptor.')
param muscriptorWorkerImageTag string = 'bootstrap'

@description('Client ID público de Google Auth Platform para la aplicación web.')
param googleClientId string

var resourceGroupName = 'musictotab'
var commonTags = {
  application: 'musictotab'
  environment: 'test'
  managedBy: 'bicep'
}

resource resourceGroup 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: resourceGroupName
  location: location
  tags: commonTags
}

module platform './resources.bicep' = {
  name: 'musictotab-platform'
  scope: resourceGroup
  params: {
    location: location
    commonTags: commonTags
    postgresqlAdminPassword: postgresqlAdminPassword
    jwtSecret: jwtSecret
    computeControlToken: computeControlToken
    huggingFaceToken: huggingFaceToken
    sshPublicKey: sshPublicKey
    gpuAdminUsername: gpuAdminUsername
    deployGpuVm: deployGpuVm
    gpuImageId: gpuImageId
    apiImageTag: apiImageTag
    webImageTag: webImageTag
    controllerImageTag: controllerImageTag
    workerImageTag: workerImageTag
    muscriptorImageTag: muscriptorImageTag
    separationImageTag: separationImageTag
    muscriptorWorkerImageTag: muscriptorWorkerImageTag
    googleClientId: googleClientId
  }
}

output resourceGroupName string = resourceGroup.name
output location string = location
output platform object = platform.outputs
