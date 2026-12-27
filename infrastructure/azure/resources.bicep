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

param sshPublicKey string
param gpuAdminUsername string
param deployGpuVm bool
param gpuImageId string
param apiImageTag string
param webImageTag string
param controllerImageTag string
param workerImageTag string
param muscriptorImageTag string
param separationImageTag string
param muscriptorWorkerImageTag string
param googleClientId string

var suffix = take(uniqueString(subscription().id, resourceGroup().id), 8)
var acrName = 'mtt${suffix}'
var artifactStorageName = 'mttart${suffix}'
var keyVaultName = 'kv-mtt-${suffix}'
var postgresName = 'psql-mtt-${suffix}'
var apiAppName = 'app-mtt-api-${suffix}'
var webAppName = 'app-mtt-web-${suffix}'
var functionAppName = 'func-mtt-${suffix}'
var gpuVmName = 'vm-musictotab-gpu'
var apiUrl = 'https://${apiAppName}.azurewebsites.net'
var webUrl = 'https://${webAppName}.azurewebsites.net'
var functionUrl = 'https://${functionAppName}.azurewebsites.net'
var acrServer = '${acrName}.azurecr.io'
var apiImage = '${acrServer}/mtt-api:${apiImageTag}'
var webImage = '${acrServer}/mtt-web:${webImageTag}'
var controllerImage = '${acrServer}/mtt-compute-controller:${controllerImageTag}'
var workerImage = '${acrServer}/mtt-worker-gpu:${workerImageTag}'
var muscriptorImage = '${acrServer}/mtt-muscriptor-gpu:${muscriptorImageTag}'
var separationImage = '${acrServer}/mtt-worker-separation:${separationImageTag}'
var muscriptorWorkerImage = '${acrServer}/mtt-worker-muscriptor-bridge:${muscriptorWorkerImageTag}'
var usePreparedGpuImage = !empty(gpuImageId)

var storageBlobDataContributorRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
var keyVaultSecretsUserRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
var acrPullRoleId = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')

resource logWorkspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-musictotab'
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
  name: 'appi-musictotab'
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
          // El navegador carga el audio original directamente con una URL SAS.
          // PUT debe estar permitido para que el preflight CORS de Blob Storage
          // acepte la subida desde la aplicación web.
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
  name: 'mtt-artifacts'
  properties: {
    publicAccess: 'None'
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
    name: 'Basic'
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

var databaseUrl = 'postgresql+asyncpg://mttadmin:${uriComponent(postgresqlAdminPassword)}@${postgres.properties.fullyQualifiedDomainName}:5432/mtt?ssl=require'

resource databaseUrlSecret 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: keyVault
  name: 'database-url'
  properties: {
    value: databaseUrl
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

resource appServicePlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'asp-musictotab'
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

resource apiApp 'Microsoft.Web/sites@2023-12-01' = {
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
        { name: 'MTT_COMPUTE_CONTROL_BACKEND', value: 'webhook' }
        { name: 'MTT_COMPUTE_CONTROL_URL', value: '${functionUrl}/api/activate' }
        { name: 'MTT_COMPUTE_CONTROL_TOKEN', value: '@Microsoft.KeyVault(SecretUri=https://${keyVault.name}.vault.azure.net/secrets/${computeTokenSecret.name})' }
        { name: 'MTT_COMPUTE_IDLE_SECONDS', value: '300' }
        { name: 'MTT_MUSCRIPTOR_ENABLED', value: 'true' }
        { name: 'MTT_MUSCRIPTOR_BASE_URL', value: 'http://127.0.0.1:8222' }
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

resource webApp 'Microsoft.Web/sites@2023-12-01' = {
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
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
        { name: 'DOCKER_REGISTRY_SERVER_URL', value: 'https://${acrServer}' }
        { name: 'PORT', value: '3000' }
        { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
        { name: 'WEBSITES_PORT', value: '3000' }
      ]
      ftpsState: 'Disabled'
      healthCheckPath: '/'
      http20Enabled: true
      linuxFxVersion: 'DOCKER|${webImage}'
      minTlsVersion: '1.2'
    }
  }
}

resource functionApp 'Microsoft.Web/sites@2023-12-01' = {
  name: functionAppName
  location: location
  tags: commonTags
  kind: 'app,linux,container'
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    httpsOnly: true
    serverFarmId: appServicePlan.id
    siteConfig: {
      acrUseManagedIdentityCreds: true
      appSettings: [
        { name: 'DOCKER_REGISTRY_SERVER_URL', value: 'https://${acrServer}' }
        { name: 'PORT', value: '8080' }
        { name: 'WEBSITES_CONTAINER_START_TIME_LIMIT', value: '600' }
        { name: 'WEBSITES_ENABLE_APP_SERVICE_STORAGE', value: 'false' }
        { name: 'WEBSITES_PORT', value: '8080' }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
        { name: 'AZURE_SUBSCRIPTION_ID', value: subscription().subscriptionId }
        { name: 'MTT_GPU_RESOURCE_GROUP', value: resourceGroup().name }
        { name: 'MTT_GPU_VM_NAME', value: gpuVmName }
        { name: 'MTT_API_COMPUTE_DEMAND_URL', value: '${apiUrl}/v1/system/compute-demand' }
        { name: 'MTT_API_COMPUTE_STATUS_URL', value: '${apiUrl}/v1/system/compute-status' }
        { name: 'MTT_COMPUTE_CONTROL_TOKEN', value: '@Microsoft.KeyVault(SecretUri=https://${keyVault.name}.vault.azure.net/secrets/${computeTokenSecret.name})' }
        { name: 'MTT_RECONCILE_INTERVAL_SECONDS', value: '15' }
      ]
      alwaysOn: true
      ftpsState: 'Disabled'
      healthCheckPath: '/healthz'
      http20Enabled: true
      linuxFxVersion: 'DOCKER|${controllerImage}'
      minTlsVersion: '1.2'
    }
  }
}

resource gpuNetworkSecurityGroup 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: 'nsg-musictotab-gpu'
  location: location
  tags: commonTags
  properties: {
    securityRules: []
  }
}

resource virtualNetwork 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-musictotab'
  location: location
  tags: commonTags
  properties: {
    addressSpace: {
      addressPrefixes: ['10.42.0.0/16']
    }
    subnets: [
      {
        name: 'snet-gpu'
        properties: {
          addressPrefix: '10.42.1.0/24'
          networkSecurityGroup: {
            id: gpuNetworkSecurityGroup.id
          }
        }
      }
    ]
  }
}

resource gpuPublicIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = if (deployGpuVm) {
  name: 'pip-musictotab-gpu'
  location: location
  tags: commonTags
  sku: {
    name: 'Standard'
  }
  properties: {
    publicIPAllocationMethod: 'Static'
  }
}

resource gpuNic 'Microsoft.Network/networkInterfaces@2024-05-01' = if (deployGpuVm) {
  name: 'nic-musictotab-gpu'
  location: location
  tags: commonTags
  properties: {
    enableAcceleratedNetworking: true
    ipConfigurations: [
      {
        name: 'ipconfig1'
        properties: {
          privateIPAllocationMethod: 'Dynamic'
          publicIPAddress: {
            id: gpuPublicIp.id
          }
          subnet: {
            id: resourceId('Microsoft.Network/virtualNetworks/subnets', virtualNetwork.name, 'snet-gpu')
          }
        }
      }
    ]
  }
}

var bootstrapSource = loadTextContent('gpu-bootstrap.sh')
var bootstrap01 = replace(bootstrapSource, '__KEY_VAULT_NAME__', keyVault.name)
var bootstrap02 = replace(bootstrap01, '__WEB_URL__', webUrl)
var bootstrap03 = replace(bootstrap02, '__STORAGE_URL__', 'https://${artifactStorage.name}.blob.${environment().suffixes.storage}')
var bootstrap04 = replace(bootstrap03, '__FUNCTION_URL__', functionUrl)
var bootstrap05 = replace(bootstrap04, '__API_URL__', apiUrl)
var bootstrap06 = replace(bootstrap05, '__ACR_NAME__', registry.name)
var bootstrap07 = replace(bootstrap06, '__ACR_SERVER__', acrServer)
var bootstrap08 = replace(bootstrap07, '__MUSCRIPTOR_IMAGE__', muscriptorImage)
var bootstrap09 = replace(bootstrap08, '__WORKER_IMAGE__', workerImage)
var bootstrap10 = replace(bootstrap09, '__SEPARATION_IMAGE__', separationImage)
var bootstrapFinal = replace(bootstrap10, '__MUSCRIPTOR_WORKER_IMAGE__', muscriptorWorkerImage)

resource gpuDataDisk 'Microsoft.Compute/disks@2024-03-02' = if (deployGpuVm) {
  name: 'disk-musictotab-gpu-runtime-pv2'
  location: location
  tags: commonTags
  sku: {
    name: 'PremiumV2_LRS'
  }
  properties: {
    creationData: {
      createOption: 'Empty'
    }
    diskSizeGB: 128
    diskIOPSReadWrite: 3000
    diskMBpsReadWrite: 125
  }
}

resource gpuVm 'Microsoft.Compute/virtualMachines@2024-07-01' = if (deployGpuVm) {
  name: gpuVmName
  location: location
  tags: commonTags
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    diagnosticsProfile: {
      bootDiagnostics: {
        enabled: true
      }
    }
    hardwareProfile: {
      vmSize: 'Standard_NC4as_T4_v3'
    }
    networkProfile: {
      networkInterfaces: [
        {
          id: gpuNic.id
          properties: {
            primary: true
          }
        }
      ]
    }
    osProfile: {
      adminUsername: gpuAdminUsername
      computerName: 'mtt-gpu'
      ...(!usePreparedGpuImage ? {
        customData: base64(bootstrapFinal)
      } : {})
      linuxConfiguration: {
        disablePasswordAuthentication: true
        provisionVMAgent: true
        ssh: {
          publicKeys: [
            {
              keyData: sshPublicKey
              path: '/home/${gpuAdminUsername}/.ssh/authorized_keys'
            }
          ]
        }
      }
    }
    storageProfile: {
      imageReference: usePreparedGpuImage ? {
        id: gpuImageId
      } : {
        offer: 'ubuntu-hpc'
        publisher: 'microsoft-dsvm'
        sku: '2204-v100'
        version: '22.04.2026080301'
      }
      osDisk: {
        caching: 'ReadWrite'
        createOption: 'FromImage'
        diskSizeGB: 64
        managedDisk: {
          storageAccountType: 'Premium_LRS'
        }
      }
      dataDisks: [
        {
          caching: 'None'
          createOption: 'Attach'
          deleteOption: 'Detach'
          lun: 0
          managedDisk: {
            id: gpuDataDisk!.id
          }
          name: gpuDataDisk!.name
        }
      ]
    }
  }
}

resource vmPowerRole 'Microsoft.Authorization/roleDefinitions@2022-04-01' = {
  name: guid(resourceGroup().id, 'musictotab-gpu-power-operator')
  properties: {
    assignableScopes: [resourceGroup().id]
    description: 'Permite a la Function de MusicToTab leer, arrancar y desasignar sólo la VM GPU.'
    permissions: [
      {
        actions: [
          'Microsoft.Compute/virtualMachines/read'
          'Microsoft.Compute/virtualMachines/instanceView/read'
          'Microsoft.Compute/virtualMachines/start/action'
          'Microsoft.Compute/virtualMachines/deallocate/action'
        ]
        dataActions: []
        notActions: []
        notDataActions: []
      }
    ]
    roleName: 'MusicToTab GPU Power Operator'
    type: 'CustomRole'
  }
}

resource apiBlobRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(artifactStorage.id, apiApp.id, storageBlobDataContributorRoleId)
  scope: artifactStorage
  properties: {
    principalId: apiApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: storageBlobDataContributorRoleId
  }
}

resource apiKeyVaultRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, apiApp.id, keyVaultSecretsUserRoleId)
  scope: keyVault
  properties: {
    principalId: apiApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: keyVaultSecretsUserRoleId
  }
}

resource apiAcrRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, apiApp.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: apiApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource webAcrRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, webApp.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: webApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource functionAcrRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, functionApp.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource functionKeyVaultRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, functionApp.id, keyVaultSecretsUserRoleId)
  scope: keyVault
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: keyVaultSecretsUserRoleId
  }
}

resource gpuBlobRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployGpuVm) {
  name: guid(artifactStorage.id, gpuVm.id, storageBlobDataContributorRoleId)
  scope: artifactStorage
  properties: {
    principalId: gpuVm!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: storageBlobDataContributorRoleId
  }
}

resource gpuKeyVaultRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployGpuVm) {
  name: guid(keyVault.id, gpuVm.id, keyVaultSecretsUserRoleId)
  scope: keyVault
  properties: {
    principalId: gpuVm!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: keyVaultSecretsUserRoleId
  }
}

resource gpuAcrRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployGpuVm) {
  name: guid(registry.id, gpuVm.id, acrPullRoleId)
  scope: registry
  properties: {
    principalId: gpuVm!.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: acrPullRoleId
  }
}

resource functionVmPowerRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (deployGpuVm) {
  name: guid(gpuVm.id, functionApp.id, vmPowerRole.id)
  scope: gpuVm
  properties: {
    principalId: functionApp.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: vmPowerRole.id
  }
}

output resourceNames object = {
  apiApp: apiApp.name
  appServicePlan: appServicePlan.name
  artifactStorage: artifactStorage.name
  containerRegistry: registry.name
  functionApp: functionApp.name
  gpuVm: deployGpuVm ? gpuVm!.name : ''
  keyVault: keyVault.name
  postgres: postgres.name
  webApp: webApp.name
}
output urls object = {
  api: apiUrl
  computeController: '${functionUrl}/api/activate'
  web: webUrl
}
