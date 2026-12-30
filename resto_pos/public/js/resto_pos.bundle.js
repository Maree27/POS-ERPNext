import { createApp } from "vue";
import App from "./resto/App.vue";
import Icon from "./resto/Icon.vue";
import SignIn from "./resto/SignIn.vue";
import Sheet from "./resto/Sheet.vue";
import { boot, can, clock, money, qty } from "./resto/store";

const app = createApp(boot.sign_in ? SignIn : App);
app.component("Icon", Icon);
app.component("Sheet", Sheet);
app.config.globalProperties.$can = can;
app.config.globalProperties.$money = money;
app.config.globalProperties.$qty = qty;
app.config.globalProperties.$clock = clock;
app.mount("#app");
