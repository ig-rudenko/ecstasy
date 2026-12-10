<template>
    <div class="snow sticky top-0 pointer-events-none" aria-hidden="true">
        <span v-for="i in 20" :key="i" class="snowflake"></span>
    </div>
</template>

<style lang="scss">
.snowflake {
    width: var(--size);
    height: var(--size);
    background: url("/img/weather/snow.png") center / contain no-repeat;
    border-radius: 50%;
    position: absolute;
    top: -5vh;
    z-index: 9999;
}

@keyframes snowfall {
    0% {
        transform: translate3d(var(--left-ini), 0, 0);
    }
    100% {
        transform: translate3d(var(--left-end), 103vh, 0);
    }
}

@for $i from 1 through 20 {
    .snowflake:nth-child(#{$i}) {
        --size: #{random(5) * 0.2}vw;
        --left-ini: #{random(20) - 10}vw;
        --left-end: #{random(20) - 10}vw;
        left: #{random(90)}vw;
        animation: snowfall #{5 + random(10)}s linear infinite;
        animation-delay: -#{random(10)}s;
    }
}

@media (width < 640px) {
    .snowflake:nth-child(n + 11) {
        display: none;
    }
}

@media (prefers-reduced-motion: reduce) {
    .snow {
        display: none;
    }
}
</style>
