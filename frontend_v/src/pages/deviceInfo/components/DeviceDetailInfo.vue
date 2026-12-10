<template>
    <div>
        <Button
            v-tooltip.right="'Подробная информация'"
            outlined
            @click="visible = true"
            class="rounded-2xl not-sm:px-2 shadow-sm border-none"
        >
            <svg
                xmlns="http://www.w3.org/2000/svg"
                class="w-5.5 h-5.5 sm:w-7.5 sm:h-7.5"
                fill="currentColor"
                viewBox="0 0 16 16"
            >
                <path
                    d="M8 16A8 8 0 1 0 8 0a8 8 0 0 0 0 16m.93-9.412-1 4.705c-.07.34.029.533.304.533.194 0 .487-.07.686-.246l-.088.416c-.287.346-.92.598-1.465.598-.703 0-1.002-.422-.808-1.319l.738-3.468c.064-.293.006-.399-.287-.47l-.451-.081.082-.381 2.29-.287zM8 5.5a1 1 0 1 1 0-2 1 1 0 0 1 0 2"
                />
            </svg>
        </Button>
    </div>

    <Drawer
        v-model:visible="visible"
        class="w-full md:w-80! lg:w-140!"
        position="right"
        :modal="false"
        :dismissable="false"
    >
        <template #header>
            <div class="text-xl sm:text-2xl">Детальная информация</div>
        </template>
        <div v-if="generalInfo.zabbixInfo" class="flex flex-col gap-3">
            <div v-if="generalInfo" class="font-mono text-xs sm:text-sm py-1 space-y-1">
                <div v-if="generalInfo.vendor">Vendor: {{ generalInfo.vendor }}</div>
                <div v-if="generalInfo.model">Model: {{ generalInfo.model }}</div>
                <div v-if="generalInfo.serialNumber">Серийный номер: {{ generalInfo.serialNumber }}</div>
                <div v-if="generalInfo.osVersion">Версия ОС: {{ generalInfo.osVersion }}</div>
            </div>

            <Divider />

            <div v-if="images.length" class="border flex flex-wrap p-3 rounded-xl border-gray-200 dark:border-gray-600">
                <div v-for="image in images" :key="image.url" class="p-3">
                    <Image :src="image.url" :alt="image.caption || 'Фото оборудования'" width="120" preview />
                    <div v-if="image.caption" class="text-sm">{{ image.caption }}</div>
                </div>
            </div>

            <div v-if="generalInfo.zabbixInfo.description" class="p-3 border rounded-xl text-xs sm:text-sm">
                {{ generalInfo.zabbixInfo.description }}
            </div>

            <div class="grid grid-cols-3 gap-4 font-mono text-xs sm:text-sm wrap-break-word">
                <template v-for="(value, key) in generalInfo.zabbixInfo.inventory">
                    <div>{{ key }}:</div>
                    <div class="whitespace-break-spaces col-span-2">{{ value }}</div>
                </template>
            </div>
        </div>
    </Drawer>
</template>

<script lang="ts">
import { defineComponent, PropType } from "vue";
import Image from "primevue/image";

import { getProtectedImage } from "@/helpers/images";
import type { DeviceTypeImage, GeneralInfo } from "../GeneralInfo";

export default defineComponent({
    props: {
        generalInfo: { required: true, type: Object as PropType<GeneralInfo> },
    },
    components: { Image },
    data() {
        return {
            images: [] as DeviceTypeImage[],
            visible: false,
            imageRequest: 0,
        };
    },
    computed: {
        galleryImages(): DeviceTypeImage[] | undefined {
            return this.visible ? this.generalInfo.images : undefined;
        },
    },
    watch: {
        async galleryImages(images: DeviceTypeImage[] | undefined) {
            const request = ++this.imageRequest;
            this.clearImages();
            if (!images?.length) return;

            const loaded = await Promise.all(
                images.map(async (image) => ({ ...image, url: await getProtectedImage(image.url) }))
            );
            if (request === this.imageRequest) {
                this.images = loaded.filter((image) => image.url);
            } else {
                loaded.forEach((image) => URL.revokeObjectURL(image.url));
            }
        },
    },
    beforeUnmount() {
        this.imageRequest++;
        this.clearImages();
    },
    methods: {
        clearImages() {
            this.images.forEach((image) => URL.revokeObjectURL(image.url));
            this.images = [];
        },
    },
});
</script>
