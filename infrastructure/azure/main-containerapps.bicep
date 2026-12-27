targetScope = 'subscription'

@description('Región única de la nueva plataforma. West Europe ofrece Container Apps serverless GPU T4.')
param location string = 'westeurope'

@description('Grupo de recursos obligatorio para MusicToTab. El grupo ya existe; los recursos nuevos sí se crean en West Europe.')
param resourceGroupName string = 'musictotab'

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
param huggingFaceToken string

@description('Añade el perfil serverless Consumption-GPU-NC8as-T4 al entorno. Activarlo sólo cuando la cuota T4 del entorno sea mayor que cero.')
param enableGpuProfile bool = false

@description('Despliega App Service y Container Apps. La primera ejecución debe dejarlo a false para crear ACR y publicar las imágenes.')
param deployApplications bool = false

@description('Despliega MuScriptor y su coordinador. Requiere un token real de Hugging Face; puede activarse después sin afectar a separación.')
param deployMuscriptor bool = false

param apiImageTag string = 'bootstrap'
param webImageTag string = 'bootstrap'
param workerImageTag string = 'bootstrap'
param muscriptorImageTag string = 'bootstrap'
param bridgeImageTag string = 'bootstrap'

@description('Client ID público de Google Auth Platform para la aplicación web.')
param googleClientId string

var commonTags = {
  application: 'musictotab'
  environment: 'test'
  managedBy: 'bicep'
  architecture: 'containerapps-serverless-gpu'
}

resource resourceGroup 'Microsoft.Resources/resourceGroups@2024-03-01' existing = {
  name: resourceGroupName
}

module platform './containerapps.bicep' = {
  name: 'musictotab-containerapps-westeurope'
  scope: resourceGroup
  params: {
    location: location
    commonTags: commonTags
    postgresqlAdminPassword: postgresqlAdminPassword
    jwtSecret: jwtSecret
    computeControlToken: computeControlToken
    huggingFaceToken: huggingFaceToken
    enableGpuProfile: enableGpuProfile
    deployApplications: deployApplications
    deployMuscriptor: deployMuscriptor
    apiImageTag: apiImageTag
    webImageTag: webImageTag
    workerImageTag: workerImageTag
    muscriptorImageTag: muscriptorImageTag
    bridgeImageTag: bridgeImageTag
    googleClientId: googleClientId
  }
}

output resourceGroupName string = resourceGroup.name
output location string = location
output platform object = platform.outputs
