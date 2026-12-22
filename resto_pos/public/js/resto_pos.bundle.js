import { createApp } from "vue";
import App from "./resto/App.vue";
import Icon from "./resto/Icon.vue";
import Sheet from "./resto/Sheet.vue";
import { can, clock, money, qty } from "./resto/store";

const app = createApp(App);
app.component("Icon", Icon);
app.component("Sheet", Sheet);
app.config.globalProperties.$can = can;
app.config.globalProperties.$money = money;
app.config.globalProperties.$qty = qty;
app.config.globalProperties.$clock = clock;
app.mount("#app");
