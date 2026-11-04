package com.hucha.item;

import com.hucha.HuchaMod;
import net.fabricmc.fabric.api.itemgroup.v1.FabricItemGroup;
import net.fabricmc.fabric.api.itemgroup.v1.ItemGroupEvents;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.ResourceKey;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.item.CreativeModeTab;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;

public class ModItems {
	public static final Item MONEDA = register(new Item(new Item.Properties()), "moneda");

	public static final ResourceKey<CreativeModeTab> HUCHA_TAB_KEY = ResourceKey.create(BuiltInRegistries.CREATIVE_MODE_TAB.key(), ResourceLocation.fromNamespaceAndPath(HuchaMod.MOD_ID, "hucha"));
	public static final CreativeModeTab HUCHA_TAB = FabricItemGroup.builder()
			.icon(() -> new ItemStack(MONEDA))
			.title(Component.translatable("itemGroup.hucha"))
			.build();

	public static Item register(Item item, String id) {
		return Registry.register(BuiltInRegistries.ITEM, ResourceLocation.fromNamespaceAndPath(HuchaMod.MOD_ID, id), item);
	}

	public static void initialize() {
		Registry.register(BuiltInRegistries.CREATIVE_MODE_TAB, HUCHA_TAB_KEY, HUCHA_TAB);
		ItemGroupEvents.modifyEntriesEvent(HUCHA_TAB_KEY).register(tab -> {
			tab.accept(MONEDA);
		});
	}
}
