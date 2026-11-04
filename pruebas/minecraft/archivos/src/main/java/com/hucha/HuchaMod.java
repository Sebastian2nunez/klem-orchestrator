package com.hucha;

import com.hucha.item.ModItems;
import net.fabricmc.api.ModInitializer;

public class HuchaMod implements ModInitializer {
	public static final String MOD_ID = "hucha";

	@Override
	public void onInitialize() {
		ModItems.initialize();
	}
}
