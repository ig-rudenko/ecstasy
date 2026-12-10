export interface ZabbixMapInfo {
    sysmapid: number;
    name: string;
}

export interface ZabbixInfo {
    description: string;
    inventory: any;
    monitoringAvailable: number;
    maps: ZabbixMapInfo[];
}

export interface DeviceTypeImage {
    url: string;
    caption: string;
}

export interface GeneralInfo {
    coords: number[] | null;
    deviceIP: string;
    deviceName: string;
    elasticStackLink: string;
    zabbixHostID: number;
    zabbixInfo: ZabbixInfo;
    zabbixURL: string;
    consoleURL: string;
    uptime: number;
    vendor: string | null;
    model: string | null;
    images: DeviceTypeImage[];
    serialNumber: string | null;
    osVersion: string | null;
}
