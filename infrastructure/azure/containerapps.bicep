targetScope = 'resourceGroup'

param location string
param commonTags object

@secure()
param postgresqlAdminPassword string

@secure()
param jwtSecret string

@secure()
param computeControlToken string

@secure()
param huggingFaceToken string

param enableGpuProfile bool
param deployApplications bool
param deployMuscriptor bool
param apiImageTag string
param webImageTag string
param workerImageTag string
param muscriptorImageTag string
param bridgeImageTag string
param googleClientId string

var suffix = take(uniqueString(subscription().id, resourceGroup().id, location, 'containerapps'), 8)
var acrName = 'mttwe${suffix}'
var artifactStorageName = 'mttartwe${suffix}'
var keyVaultName = 'kv-mtt-we-${suffix}'
var postgresName = 'psql-mtt-we-${suffix}'
var appServicePlanName = 'asp-mtt-we-${suffix}'
var apiAppName = 'app-mtt-api-we-${suffix}'
var webAppName = 'app-mtt-web-we-${suffix}'
var containerAppsEnvironmentName = 'cae-mtt-we-${suffix}'
var containerAppsIdentityName = 'id-mtt-ca-we-${suffix}'
var gpuWorkerName = 'ca-mtt-gpu-${suffix}'
var muscriptorName = 'ca-mtt-ms-${suffix}'
var bridgeName = 'ca-mtt-ms-bridge-${suffix}'
var logWorkspaceName = 'log-mtt-we-${suffix}'
var appInsightsName = 'appi-mtt-we-${suffix}'
var artifactContainerName = 'mtt-artifacts'
var modelCacheShareName = 'model-cache'
var modelCacheEnvironmentStorageName = 'modelcache'
var apiUrl = 'https://${apiAppName}.azurewebsites.net'
var webUrl = 'https://${webAppName}.azurewebsites.net'
var acrServer = '${acrName}.azurecr.io'
var apiImage = '${acrServer}/mtt-api:${apiImageTag}'
var webImage = '${acrServer}/mtt-web:${webImageTag}'
var workerImage = '${acrServer}/mtt-worker-gpu:${workerImageTag}'
var muscriptorImage = '${acrServer}/mtt-muscriptor-gpu:${muscriptorImageTag}'
var bridgeImage = '${acrServer}/mtt-serverless-bridge:${bridgeImageTag}'

var storageBlobDataContributorRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
var keyVaultSecretsUserRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
var acrPullRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')

var databaseUrl = 'postgresql+asyncpg://mttadmin:${uriComponent(postgresqlAdminPassword)}@${postgres.properties.fullyQualifiedDomainName}:5432/mtt?ssl=require'
var kedaDatabaseUrl = 'postgresql://mttadmin:${uriComponent(postgresqlAdminPassword)}@${postgres.properties.fullyQualifiedDomainName}:5432/mtt?sslmode=require'
var activeStatesSql = '\'waiting_for_compute\',\'queued\',\'retrying\',\'reviewable\',\'running\''
var commonDemandSql = 'cancel_requested = false AND state IN (${activeStatesSql}) AND params->>\'execution_target\' = \'gpu\''
var adapterDemandSql = 'SELECT COUNT(*) FROM processing_jobs WHERE ${commonDemandSql} AND COALESCE(params->>\'transcription_engine\', \'separation\') <> \'muscriptor\''
var muscriptorDemandSql = 'SELECT COUNT(*) FROM processing_jobs WHERE ${commonDemandSql} AND params->>\'transcription_engine\' = \'muscriptor\''

resource logWorkspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logWorkspaceName
  location: location
  tags: commonTags
  properties: {
    retentionInDays: 30
    sku: {
      name: 'PerGB2018'
    }
    workspaceCapping: {
      dailyQuotaGb: 1
    }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: appInsightsName
  location: location
  kind: 'web'
  tags: commonTags
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logWorkspace.id
    DisableIpMasking: false
    IngestionMode: 'LogAnalytics'
    RetentionInDays: 30
  }
}

resource artifactStorage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: artifactStorageName
  location: location
  tags: commonTags
  sku: {
    name: 'Standard_LRS'
  }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: true
    defaultToOAuthAuthentication: true
    minimumTlsVersion: 'TLS1_2'
    publicNetworkAccess: 'Enabled'
    supportsHttpsTrafficOnly: true
  }
}

resource artifactBlobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: artifactStorage
  name: 'default'
  properties: {
    cors: {
      corsRules: [
        {
          allowedHeaders: ['*']
          allowedMethods: ['GET', 'HEAD', 'PUT']
          allowedOrigins: [webUrl]
          exposedHeaders: ['*']
          maxAgeInSeconds: 3600
        }
      ]
    }
    deleteRetentionPolicy: {
      enabled: true
      days: 7
    }
  }
}

resource artifactContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: artifactBlobService
  name: artifactContainerName
  properties: {
    publicAccess: 'None'
  }
}

resource artifactFileService 'Microsoft.Storage/storageAccounts/fileServices@2023-05-01' = {
  parent: artifactStorage
  name: 'default'
}

resource modelCacheShare 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = {
  parent: artifactFileService
  name: modelCacheShareName
  properties: {
    accessTier: 'TransactionOptimized'
    enabledProtocols: 'SMB'
    shareQuota: 100
  }
}

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: keyVaultName
  location: location
  tags: commonTags
  properties: {
    enableRbacAuthorization: true
    enableSoftDelete: true
    publicNetworkAccess: 'Enabled'
    sku: {
      family: 'A'
      name: 'standard'
    }
    softDeleteRetentionInDays: 7
    tenantId: tenant().tenantId
  }
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: acrName
  location: location
  tags: commonTags
  sku: {
    name: 'Premium'
  }
  properties: {
    adminUserEnabled: false
    dataEndpointEnabled: false
    publicNetworkAccess: 'Enabled'
  }
}

resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: postgresName
  location: location
  tags: commonTags
  sku: {
    name: 'Standard_B1ms'
    tier: 'Burstable'
  }
  properties: {
    administratorLogin: 'mttadmin'
    administratorLoginPassword: postgresqlAdminPassword
    authConfig: {
      activeDirectoryAuth: 'Disabled'
      passwordAuth: 'Enabled'
    }
    backup: {
      backupRetentionDays: 7
      geoRedundantBackup: 'Disabled'
    }
    createMode: 'Create'
    highAvailability: {
      mode: 'Disabled'
    }
    network: {
      publicNetworkAccess: 'Enabled'
    }
    storage: {
      autoGrow: 'Enabled'
      storageSizeGB: 32
    }
    version: '16'
  }
}

resource postgresDatabase 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: postgres
  name: 'mtt'
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}

resource postgresAzureFirewall 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = {
  parent: postgres
  name: 'AllowAzureServices'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

resource databaseUrlSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'database-url'
  properties: {
    value: databaseUrl
  }
}

resource kedaDatabaseUrlSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'keda-database-url'
  properties: {
    value: kedaDatabaseUrl
  }
}

resource postgresPasswordSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'postgres-admin-password'
  properties: {
    value: postgresqlAdminPassword
  }
}

resource jwtSecretResource 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'jwt-secret'
  properties: {
    value: jwtSecret
  }
}

resource computeTokenSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'compute-control-token'
  properties: {
    value: computeControlToken
  }
}

resource huggingFaceTokenSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'huggingface-token'
  properties: {
    value: huggingFaceToken
  }
}

resource containerAppsIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: containerAppsIdentityName
  location: location
  tags: commonTags
}

resource containerAppsAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, containerAppsIdentity.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: containerAppsIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource containerAppsBlobAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(artifactStorage.id, containerAppsIdentity.id, storageBlobDataContributorRoleId)
  scope: artifactStorage
  properties: {
    principalId: containerAppsIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: storageBlobDataContributorRoleId
  }
}

resource containerAppsEnvironment 'Microsoft.App/managedEnvironments@2025-01-01' = {
  name: containerAppsEnvironmentName
  location: location
  tags: commonTags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logWorkspace.properties.customerId
        sharedKey: listKeys(logWorkspace.id, logWorkspace.apiVersion).primarySharedKey
      }
    }
    workloadProfiles: concat([
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ], enableGpuProfile ? [
      {
        name: 'gpu-t4'
        workloadProfileType: 'Consumption-GPU-NC8as-T4'
      }
    ] : [])
    zoneRedundant: false
  }
}

resource containerAppsModelCache 'Microsoft.App/managedEnvironments/storages@2025-01-01' = {
  parent: containerAppsEnvironment
  name: modelCacheEnvironmentStorageName
  properties: {
    azureFile: {
      accessMode: 'ReadWrite'
      accountKey: listKeys(artifactStorage.id, artifactStorage.apiVersion).keys[0].value
      accountName: artifactStorage.name
      shareName: modelCacheShare.name
    }
  }
}

resource appServicePlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: appServicePlanName
  location: location
  tags: commonTags
  kind: 'linux'
  sku: {
    capacity: 1
    name: 'B1'
    size: 'B1'
    tier: 'Basic'
  }
  properties: {
    reserved: true
  }
}

resource apiApp 'Microsoft.Web/sites@2023-12-01' = if (deployApplications) {
  name: apiAppName
  location: location
  tags: commonTags
  kind: 'app,linux,container'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    clientAffinityEnabled: false
    httpsOnly: true
    serverFarmId: appServicePlan.id
    siteConfig: {
      acrUseManagedIdentityCreds: true
      alwaysOn: true
      appSettings: [
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
        { name: 'DOCKER_REGISTRY_SERVER_URL', value: 'https://${acrServer}' }
        { name: 'PORT', value: '8000' }
        { name: 'WEBSITES_CONTAINER_START_TIME_LIMIT', value: '1800' }
        { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
        { name: 'WEBSITES_PORT', value: '8000' }
        { name: 'MTT_ENVIRONMENT', value: 'production' }
        { name: 'MTT_DATABASE_URL', value: '@Microsoft.KeyVault(SecretUri=https://${keyVault.name}.vault.azure.net/secrets/${databaseUrlSecret.name})' }
        { name: 'MTT_QUEUE_BACKEND', value: 'database' }
        { name: 'MTT_JWT_SECRET', value: '@Microsoft.KeyVault(SecretUri=https://${keyVault.name}.vault.azure.net/secrets/${jwtSecretResource.name})' }
        { name: 'MTT_AUTH_DISABLED', value: 'false' }
        { name: 'MTT_GOOGLE_CLIENT_ID', value: googleClientId }
        { name: 'MTT_COOKIE_SECURE', value: 'true' }
        { name: 'MTT_CORS_ORIGINS', value: '["${webUrl}"]' }
        { name: 'MTT_STORAGE_BACKEND', value: 'azure_blob' }
        { name: 'MTT_AZURE_STORAGE_ACCOUNT_URL', value: 'https://${artifactStorage.name}.blob.${environment().suffixes.storage}' }
        { name: 'MTT_AZURE_STORAGE_CONTAINER', value: artifactContainer.name }
        { name: 'MTT_RETENTION_DERIVED_DAYS', value: '30' }
        { name: 'MTT_QUALITY_PROFILE_ENABLED', value: 'true' }
        { name: 'MTT_DEFAULT_SEPARATION_PROFILE', value: 'quality' }
        { name: 'MTT_COMPUTE_BACKEND', value: 'cuda' }
        { name: 'MTT_COMPUTE_CONTROL_BACKEND', value: 'serverless' }
        { name: 'MTT_COMPUTE_CONTROL_TOKEN', value: '@Microsoft.KeyVault(SecretUri=https://${keyVault.name}.vault.azure.net/secrets/${computeTokenSecret.name})' }
        { name: 'MTT_COMPUTE_IDLE_SECONDS', value: '300' }
        { name: 'MTT_MUSCRIPTOR_ENABLED', value: deployMuscriptor ? 'true' : 'false' }
        { name: 'MTT_MUSCRIPTOR_CAPABILITY_PROBE_ENABLED', value: 'false' }
        { name: 'MTT_MUSCRIPTOR_DEVICE', value: 'cuda' }
      ]
      ftpsState: 'Disabled'
      healthCheckPath: '/healthz'
      http20Enabled: true
      linuxFxVersion: 'DOCKER|${apiImage}'
      minTlsVersion: '1.2'
      numberOfWorkers: 1
    }
  }
}

resource webApp 'Microsoft.Web/sites@2023-12-01' = if (deployApplications) {
  name: webAppName
  location: location
  tags: commonTags
  kind: 'app,linux,container'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    clientAffinityEnabled: false
    httpsOnly: true
    serverFarmId: appServicePlan.id
    siteConfig: {
      acrUseManagedIdentityCreds: true
      alwaysOn: true
      appSettings: [
        { name: 'DOCKER_REGISTRY_SERVER_URL', value: 'https://${acrServer}' }
        { name: 'PORT', value: '3000' }
        { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
        { name: 'WEBSITES_PORT', value: '3000' }
        { name: 'NEXT_PUBLIC_API_URL', value: apiUrl }
      ]
      ftpsState: 'Disabled'
      healthCheckPath: '/'
      http20Enabled: true
      linuxFxVersion: 'DOCKER|${webImage}'
      minTlsVersion: '1.2'
      numberOfWorkers: 1
    }
  }
}

resource apiAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployApplications) {
  name: guid(registry.id, apiApp.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: apiApp!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource webAcrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployApplications) {
  name: guid(registry.id, webApp.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: webApp!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource apiBlobAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployApplications) {
  name: guid(artifactStorage.id, apiApp.id, storageBlobDataContributorRoleId)
  scope: artifactStorage
  properties: {
    principalId: apiApp!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: storageBlobDataContributorRoleId
  }
}

resource apiKeyVaultAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployApplications) {
  name: guid(keyVault.id, apiApp.id, keyVaultSecretsUserRoleId)
  scope: keyVault
  properties: {
    principalId: apiApp!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: keyVaultSecretsUserRoleId
  }
}

var containerIdentity = {
  type: 'UserAssigned'
  userAssignedIdentities: {
    '${containerAppsIdentity.id}': {}
  }
}
var containerRegistryConfiguration = [
  {
    identity: containerAppsIdentity.id
    server: acrServer
  }
]
var databaseWorkerSecrets = [
  {
    name: 'database-url'
    value: databaseUrl
  }
  {
    name: 'keda-database-url'
    value: kedaDatabaseUrl
  }
  {
    name: 'compute-control-token'
    value: computeControlToken
  }
  {
    name: 'jwt-secret'
    value: jwtSecret
  }
]
var commonWorkerEnv = [
  { name: 'MTT_ENVIRONMENT', value: 'production' }
  { name: 'MTT_DATABASE_URL', secretRef: 'database-url' }
  { name: 'MTT_QUEUE_BACKEND', value: 'database' }
  { name: 'MTT_JWT_SECRET', secretRef: 'jwt-secret' }
  { name: 'MTT_COOKIE_SECURE', value: 'true' }
  { name: 'MTT_CORS_ORIGINS', value: '["${webUrl}"]' }
  { name: 'MTT_STORAGE_BACKEND', value: 'azure_blob' }
  { name: 'MTT_AZURE_STORAGE_ACCOUNT_URL', value: 'https://${artifactStorage.name}.blob.${environment().suffixes.storage}' }
  { name: 'MTT_AZURE_STORAGE_CONTAINER', value: artifactContainer.name }
  { name: 'MTT_RETENTION_DERIVED_DAYS', value: '30' }
  { name: 'MTT_QUALITY_PROFILE_ENABLED', value: 'true' }
  { name: 'MTT_DEFAULT_SEPARATION_PROFILE', value: 'quality' }
  { name: 'MTT_COMPUTE_BACKEND', value: 'cuda' }
  { name: 'MTT_COMPUTE_CONTROL_BACKEND', value: 'serverless' }
  { name: 'MTT_COMPUTE_CONTROL_TOKEN', secretRef: 'compute-control-token' }
  { name: 'MTT_COMPUTE_STATUS_URL', value: '${apiUrl}/v1/system/compute-status' }
  { name: 'MTT_COMPUTE_IDLE_SECONDS', value: '300' }
  { name: 'MTT_CPU_THREADS', value: '8' }
  { name: 'MTT_WORK_DIR', value: '/tmp/mtt-work' }
  { name: 'MTT_DATABASE_QUEUE_POLL_SECONDS', value: '1' }
  { name: 'MTT_WORKER_MAX_JOBS', value: '1' }
  { name: 'MTT_WORKER_JOB_TIMEOUT_SECONDS', value: '7500' }
  { name: 'MTT_WORKER_STAGE_STALE_SECONDS', value: '180' }
  { name: 'AZURE_CLIENT_ID', value: containerAppsIdentity.properties.clientId }
  { name: 'KEDA_DATABASE_URL', secretRef: 'keda-database-url' }
]

resource gpuWorker 'Microsoft.App/containerApps@2025-01-01' = if (deployApplications && enableGpuProfile) {
  name: gpuWorkerName
  location: location
  tags: commonTags
  identity: containerIdentity
  properties: {
    environmentId: containerAppsEnvironment.id
    workloadProfileName: 'gpu-t4'
    configuration: {
      activeRevisionsMode: 'Single'
      registries: containerRegistryConfiguration
      secrets: databaseWorkerSecrets
    }
    template: {
      containers: [
        {
          name: 'worker'
          image: workerImage
          env: concat(commonWorkerEnv, [
            { name: 'MTT_WORKER_ID', value: 'containerapps-bs-roformer' }
            { name: 'MTT_DATABASE_WORKER_JOB_FILTER', value: 'non_muscriptor' }
            // En serverless, reclamar el trabajo antes de cargar Torch/modelos permite que la UI
            // distinga el arranque de la replica de la preparacion del modelo. Artifact Streaming
            // descarga despues las capas pesadas bajo demanda mientras el progreso ya es visible.
            { name: 'MTT_WORKER_PREWARM_MODE', value: 'none' }
            { name: 'MTT_WORKER_CAPABILITY_PROBE_ENABLED', value: 'false' }
            { name: 'MTT_MUSCRIPTOR_ENABLED', value: 'false' }
            { name: 'NVIDIA_VISIBLE_DEVICES', value: 'all' }
            { name: 'NVIDIA_DRIVER_CAPABILITIES', value: 'compute,utility' }
          ])
          resources: {
            cpu: json('8')
            memory: '56Gi'
          }
        }
      ]
      scale: {
        cooldownPeriod: 300
        maxReplicas: 1
        minReplicas: 0
        pollingInterval: 2
        rules: [
          {
            name: 'postgres-adapter-demand'
            custom: {
              auth: [
                {
                  secretRef: 'keda-database-url'
                  triggerParameter: 'connection'
                }
              ]
              metadata: {
                connectionFromEnv: 'KEDA_DATABASE_URL'
                query: adapterDemandSql
                targetQueryValue: '1'
              }
              type: 'postgresql'
            }
          }
        ]
      }
    }
  }
  dependsOn: [containerAppsAcrPull, containerAppsBlobAccess]
}

resource muscriptor 'Microsoft.App/containerApps@2025-01-01' = if (deployApplications && enableGpuProfile && deployMuscriptor) {
  name: muscriptorName
  location: location
  tags: commonTags
  identity: containerIdentity
  properties: {
    environmentId: containerAppsEnvironment.id
    workloadProfileName: 'gpu-t4'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        allowInsecure: false
        external: false
        targetPort: 8222
        transport: 'auto'
      }
      registries: containerRegistryConfiguration
      secrets: concat(databaseWorkerSecrets, [
        {
          name: 'huggingface-token'
          value: huggingFaceToken
        }
      ])
    }
    template: {
      containers: [
        {
          name: 'muscriptor'
          image: muscriptorImage
          env: [
            { name: 'HF_TOKEN', secretRef: 'huggingface-token' }
            { name: 'HUGGING_FACE_HUB_TOKEN', secretRef: 'huggingface-token' }
            { name: 'HF_HOME', value: '/models/huggingface' }
            { name: 'KEDA_DATABASE_URL', secretRef: 'keda-database-url' }
          ]
          resources: {
            cpu: json('8')
            memory: '56Gi'
          }
          volumeMounts: [
            {
              mountPath: '/models/huggingface'
              volumeName: 'model-cache'
            }
          ]
        }
      ]
      scale: {
        cooldownPeriod: 300
        maxReplicas: 1
        minReplicas: 0
        pollingInterval: 2
        rules: [
          {
            name: 'postgres-muscriptor-demand'
            custom: {
              auth: [
                {
                  secretRef: 'keda-database-url'
                  triggerParameter: 'connection'
                }
              ]
              metadata: {
                connectionFromEnv: 'KEDA_DATABASE_URL'
                query: muscriptorDemandSql
                targetQueryValue: '1'
              }
              type: 'postgresql'
            }
          }
        ]
      }
      volumes: [
        {
          name: 'model-cache'
          storageName: containerAppsModelCache.name
          storageType: 'AzureFile'
        }
      ]
    }
  }
  dependsOn: [containerAppsAcrPull, containerAppsBlobAccess]
}

resource muscriptorBridge 'Microsoft.App/containerApps@2025-01-01' = if (deployApplications && enableGpuProfile && deployMuscriptor) {
  name: bridgeName
  location: location
  tags: commonTags
  identity: containerIdentity
  properties: {
    environmentId: containerAppsEnvironment.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      registries: containerRegistryConfiguration
      secrets: databaseWorkerSecrets
    }
    template: {
      containers: [
        {
          name: 'bridge'
          image: bridgeImage
          env: concat(commonWorkerEnv, [
            { name: 'MTT_WORKER_ID', value: 'containerapps-muscriptor-bridge' }
            { name: 'MTT_DATABASE_WORKER_JOB_FILTER', value: 'muscriptor' }
            { name: 'MTT_WORKER_PREWARM_MODE', value: 'muscriptor' }
            { name: 'MTT_MUSCRIPTOR_ENABLED', value: 'true' }
            { name: 'MTT_MUSCRIPTOR_BASE_URL', value: 'https://${muscriptor!.properties.configuration.ingress.fqdn}' }
            { name: 'MTT_MUSCRIPTOR_DEVICE', value: 'cuda' }
            { name: 'MTT_MUSCRIPTOR_TIMEOUT_SECONDS', value: '7200' }
            { name: 'MTT_MUSCRIPTOR_STARTUP_TIMEOUT_SECONDS', value: '900' }
          ])
          resources: {
            cpu: json('1')
            memory: '2Gi'
          }
        }
      ]
      scale: {
        cooldownPeriod: 300
        maxReplicas: 1
        minReplicas: 0
        pollingInterval: 2
        rules: [
          {
            name: 'postgres-muscriptor-demand'
            custom: {
              auth: [
                {
                  secretRef: 'keda-database-url'
                  triggerParameter: 'connection'
                }
              ]
              metadata: {
                connectionFromEnv: 'KEDA_DATABASE_URL'
                query: muscriptorDemandSql
                targetQueryValue: '1'
              }
              type: 'postgresql'
            }
          }
        ]
      }
    }
  }
  dependsOn: [containerAppsAcrPull, containerAppsBlobAccess]
}

output acrName string = registry.name
output acrServer string = acrServer
output artifactStorageName string = artifactStorage.name
output keyVaultName string = keyVault.name
output postgresName string = postgres.name
output appServicePlanName string = appServicePlan.name
output apiAppName string = apiAppName
output apiUrl string = apiUrl
output webAppName string = webAppName
output webUrl string = webUrl
output containerAppsEnvironmentName string = containerAppsEnvironment.name
output gpuWorkerName string = gpuWorkerName
output muscriptorName string = muscriptorName
output bridgeName string = bridgeName
output gpuProfileEnabled bool = enableGpuProfile
output applicationsDeployed bool = deployApplications
output muscriptorDeployed bool = deployApplications && enableGpuProfile && deployMuscriptor
