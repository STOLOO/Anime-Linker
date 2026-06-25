import { Router, type IRouter } from "express";
import healthRouter from "./health";
import animeRouter from "./anime";
import favoritesRouter from "./favorites";
import historyRouter from "./history";
import subscriptionsRouter from "./subscriptions";
import videoRouter from "./video";

const router: IRouter = Router();

router.use(healthRouter);
router.use(animeRouter);
router.use(favoritesRouter);
router.use(historyRouter);
router.use(subscriptionsRouter);
router.use(videoRouter);

export default router;
