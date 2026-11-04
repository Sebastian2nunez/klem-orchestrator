# API de referencia: Minecraft 1.21.1 + Fabric (nombres de Mojang)

Versión: Minecraft 1.21.1 · Fabric API 0.116 · Java 21 · Nombres de clase: **MOJANG (oficiales)**.

Este proyecto NO usa Yarn. Si recuerdas un nombre de Yarn, tradúcelo con la tabla de abajo.
Usa solo lo que aparece en este archivo. Si necesitas algo que no está aquí, dilo; no lo inventes.

Las secciones 2 a 6 son código oficial de fabric-docs (carpeta `reference/1.21.1`), que compila
con esta misma versión. El mod de ejemplo se llama `example-mod`; el tuyo se llama `hucha`.

## 1. Yarn -> Mojang

| Yarn (NO usar) | Mojang (usar) |
|---|---|
| Identifier | ResourceLocation (`ResourceLocation.fromNamespaceAndPath(MOD_ID, "nombre")`) |
| Registries | BuiltInRegistries |
| Text | Component (`Component.literal`, `Component.translatable`) |
| Formatting | ChatFormatting |
| World / ServerWorld | Level / ServerLevel |
| PlayerEntity / ServerPlayerEntity | Player / ServerPlayer |
| Hand | InteractionHand |
| ActionResult / TypedActionResult | InteractionResult / InteractionResultHolder |
| Item.Settings / AbstractBlock.Settings | Item.Properties / BlockBehaviour.Properties |
| BlockWithEntity | BaseEntityBlock |
| NbtCompound | CompoundTag |
| RegistryWrapper.WrapperLookup | HolderLookup.Provider |
| writeNbt / readNbt | saveAdditional / loadAdditional |
| markDirty() | setChanged() |
| world.isClient | world.isClientSide() |
| ServerCommandSource | CommandSourceStack |
| CommandManager | Commands |
| ItemGroup / ItemGroups | CreativeModeTab / CreativeModeTabs |
| onUse (bloque) | useWithoutItem |
| appendTooltip | appendHoverText |

## 2. Componentes de datos (sustituyen al NBT de los objetos)

En 1.21.1 los objetos NO guardan datos con NBT (`getOrCreateNbt` no existe). Se usan componentes.

```java
package com.example.docs.component;

import com.mojang.serialization.Codec;
import net.minecraft.core.Registry;
import net.minecraft.core.component.DataComponentType;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import com.example.docs.ExampleMod;

public class ModComponents {
	public static final DataComponentType<Integer> CLICK_COUNT_COMPONENT = Registry.register(
			BuiltInRegistries.DATA_COMPONENT_TYPE,
			ResourceLocation.fromNamespaceAndPath(ExampleMod.MOD_ID, "click_count"),
			DataComponentType.<Integer>builder().persistent(Codec.INT).build()
	);

	public static final DataComponentType<MyCustomComponent> MY_CUSTOM_COMPONENT = Registry.register(
			BuiltInRegistries.DATA_COMPONENT_TYPE,
			ResourceLocation.fromNamespaceAndPath(ExampleMod.MOD_ID, "custom"),
			DataComponentType.<MyCustomComponent>builder().persistent(MyCustomComponent.CODEC).build()
	);

	protected static void initialize() {
		ExampleMod.LOGGER.info("Registering {} components", ExampleMod.MOD_ID);
		// Technically this method can stay empty, but some developers like to notify
		// the console, that certain parts of the mod have been successfully initialized
	}
}
```

Un componente con varios campos es un `record` con su `Codec`:

```java
package com.example.docs.component;

import com.mojang.serialization.Codec;
import com.mojang.serialization.codecs.RecordCodecBuilder;

public record MyCustomComponent(float temperature, boolean burnt) {
	public static final Codec<MyCustomComponent> CODEC = RecordCodecBuilder.create(builder -> {
		return builder.group(
			Codec.FLOAT.fieldOf("temperature").forGetter(MyCustomComponent::temperature),
			Codec.BOOL.optionalFieldOf("burnt", false).forGetter(MyCustomComponent::burnt)
		).apply(builder, MyCustomComponent::new);
	});
}
```

Leer y escribir un componente en un `ItemStack` (dentro de un objeto propio):

```java
package com.example.docs.item.custom;

import java.util.List;
import net.minecraft.ChatFormatting;
import net.minecraft.network.chat.Component;
import net.minecraft.world.InteractionHand;
import net.minecraft.world.InteractionResultHolder;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.TooltipFlag;
import net.minecraft.world.level.Level;
import com.example.docs.component.ModComponents;

public class CounterItem extends Item {
	public CounterItem(Properties settings) {
		super(settings);
	}

	@Override
	public InteractionResultHolder<ItemStack> use(Level world, Player user, InteractionHand hand) {
		ItemStack stack = user.getItemInHand(hand);

		// Don't do anything on the client
		if (world.isClientSide()) {
			return InteractionResultHolder.success(stack);
		}

		// Read the current count and increase it by one
		int count = stack.getOrDefault(ModComponents.CLICK_COUNT_COMPONENT, 0);
		stack.set(ModComponents.CLICK_COUNT_COMPONENT, ++count);

		// Return the original stack
		return InteractionResultHolder.success(stack);
	}

	@Override
	public void appendHoverText(ItemStack stack, TooltipContext context, List<Component> tooltip, TooltipFlag type) {
		if (stack.has(ModComponents.CLICK_COUNT_COMPONENT)) {
			int count = stack.get(ModComponents.CLICK_COUNT_COMPONENT);
			tooltip.add(Component.translatable("item.example-mod.counter.info", count).withStyle(ChatFormatting.GOLD));
		}
	}
}
```

## 3. Registrar objetos y pestaña creativa

```java
public class ModItems {
	public static final Item COUNTER = register(new CounterItem(
		// Valor inicial del componente
		new Item.Properties().component(ModComponents.CLICK_COUNT_COMPONENT, 0)
	), "counter");

	public static final Item SUSPICIOUS_SUBSTANCE = register(
			new Item(new Item.Properties()),
			"suspicious_substance"
	);

	public static final ResourceKey<CreativeModeTab> CUSTOM_ITEM_GROUP_KEY = ResourceKey.create(BuiltInRegistries.CREATIVE_MODE_TAB.key(), ResourceLocation.fromNamespaceAndPath(ExampleMod.MOD_ID, "item_group"));
	public static final CreativeModeTab CUSTOM_ITEM_GROUP = FabricItemGroup.builder()
			.icon(() -> new ItemStack(ModItems.COUNTER))
			.title(Component.translatable("itemGroup.example-mod"))
			.build();

	public static Item register(Item item, String id) {
		ResourceLocation itemID = ResourceLocation.fromNamespaceAndPath(ExampleMod.MOD_ID, id);
		return Registry.register(BuiltInRegistries.ITEM, itemID, item);
	}

	public static void initialize() {
		// Registrar la pestaña y meterle objetos.
		Registry.register(BuiltInRegistries.CREATIVE_MODE_TAB, CUSTOM_ITEM_GROUP_KEY, CUSTOM_ITEM_GROUP);
		ItemGroupEvents.modifyEntriesEvent(CUSTOM_ITEM_GROUP_KEY).register(itemGroup -> {
			itemGroup.accept(ModItems.SUSPICIOUS_SUBSTANCE);
			itemGroup.accept(ModItems.COUNTER);
		});
	}
}
```

Imports de ese archivo:
`net.fabricmc.fabric.api.itemgroup.v1.FabricItemGroup`, `net.fabricmc.fabric.api.itemgroup.v1.ItemGroupEvents`,
`net.minecraft.core.Registry`, `net.minecraft.core.registries.BuiltInRegistries`, `net.minecraft.network.chat.Component`,
`net.minecraft.resources.ResourceKey`, `net.minecraft.resources.ResourceLocation`, `net.minecraft.world.item.CreativeModeTab`,
`net.minecraft.world.item.Item`, `net.minecraft.world.item.ItemStack`.

Las clases `ModX` se cargan llamando a su `initialize()` desde `onInitialize()` del mod. El orden importa:
componentes, bloques, entidades de bloque, objetos.

## 4. Registrar bloques

```java
public class ModBlocks {
	public static final Block PRISMARINE_LAMP = register(
			new PrismarineLampBlock(
					BlockBehaviour.Properties.of()
							.sound(SoundType.LANTERN)
							.lightLevel(PrismarineLampBlock::getLuminance)
			), "prismarine_lamp", true
	);

	public static final Block COUNTER_BLOCK = register(
			new CounterBlock(BlockBehaviour.Properties.of()), "counter_block", true
	);

	public static Block register(Block block, String name, boolean shouldRegisterItem) {
		ResourceLocation id = ResourceLocation.fromNamespaceAndPath(ExampleMod.MOD_ID, name);

		// El objeto del bloque (para tenerlo en el inventario).
		if (shouldRegisterItem) {
			BlockItem blockItem = new BlockItem(block, new Item.Properties());
			Registry.register(BuiltInRegistries.ITEM, id, blockItem);
		}

		return Registry.register(BuiltInRegistries.BLOCK, id, block);
	}

	public static void initialize() {
		ItemGroupEvents.modifyEntriesEvent(ModItems.CUSTOM_ITEM_GROUP_KEY).register((itemGroup) -> {
			itemGroup.accept(ModBlocks.PRISMARINE_LAMP.asItem());
			itemGroup.accept(ModBlocks.COUNTER_BLOCK.asItem());
		});
	}
}
```

Imports: `net.minecraft.world.item.BlockItem`, `net.minecraft.world.level.block.Block`,
`net.minecraft.world.level.block.SoundType`, `net.minecraft.world.level.block.state.BlockBehaviour`.

Bloque con una propiedad de estado, luz según el estado, sonido y clic derecho:

```java
package com.example.docs.block.custom;

import net.minecraft.core.BlockPos;
import net.minecraft.sounds.SoundEvents;
import net.minecraft.sounds.SoundSource;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.StateDefinition;
import net.minecraft.world.level.block.state.properties.BooleanProperty;
import net.minecraft.world.phys.BlockHitResult;

public class PrismarineLampBlock extends Block {
	public static final BooleanProperty ACTIVATED = BooleanProperty.create("activated");

	public PrismarineLampBlock(Properties settings) {
		super(settings);

		// Set the default state of the block to be deactivated.
		registerDefaultState(defaultBlockState().setValue(ACTIVATED, false));
	}

	@Override
	protected void createBlockStateDefinition(StateDefinition.Builder<Block, BlockState> builder) {
		builder.add(ACTIVATED);
	}

	@Override
	protected InteractionResult useWithoutItem(BlockState state, Level world, BlockPos pos, Player player, BlockHitResult hit) {
		if (!player.getAbilities().mayBuild) {
			// Skip if the player isn't allowed to modify the world.
			return InteractionResult.PASS;
		} else {
			// Get the current value of the "activated" property
			boolean activated = state.getValue(ACTIVATED);

			// Flip the value of activated and save the new blockstate.
			world.setBlockAndUpdate(pos, state.setValue(ACTIVATED, !activated));

			// Play a click sound to emphasise the interaction.
			world.playSound(player, pos, SoundEvents.COMPARATOR_CLICK, SoundSource.BLOCKS, 1.0F, 1.0F);

			return InteractionResult.SUCCESS;
		}
	}

	public static int getLuminance(BlockState currentBlockState) {
		// Get the value of the "activated" property.
		boolean activated = currentBlockState.getValue(PrismarineLampBlock.ACTIVATED);

		// Return a light level if activated = true
		return activated ? 15 : 0;
	}
}
```

## 5. Bloque con entidad de bloque (datos que se guardan con el mundo)

El bloque:

```java
package com.example.docs.block.custom;

import com.mojang.serialization.MapCodec;
import net.minecraft.core.BlockPos;
import net.minecraft.network.chat.Component;
import net.minecraft.world.InteractionResult;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.BaseEntityBlock;
import net.minecraft.world.level.block.RenderShape;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.BlockEntityTicker;
import net.minecraft.world.level.block.entity.BlockEntityType;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.BlockHitResult;
import org.jetbrains.annotations.Nullable;
import com.example.docs.block.entity.ModBlockEntities;
import com.example.docs.block.entity.custom.CounterBlockEntity;

public class CounterBlock extends BaseEntityBlock {
	public CounterBlock(Properties settings) {
		super(settings);
	}

	@Override
	protected MapCodec<? extends BaseEntityBlock> codec() {
		return simpleCodec(CounterBlock::new);
	}

	@Override
	protected RenderShape getRenderShape(BlockState state) {
		return RenderShape.MODEL;
	}

	@Nullable
	@Override
	public BlockEntity newBlockEntity(BlockPos pos, BlockState state) {
		return new CounterBlockEntity(pos, state);
	}

	@Override
	protected InteractionResult useWithoutItem(BlockState state, Level world, BlockPos pos, Player player, BlockHitResult hit) {
		if (!(world.getBlockEntity(pos) instanceof CounterBlockEntity counterBlockEntity)) {
			return super.useWithoutItem(state, world, pos, player, hit);
		}

		counterBlockEntity.incrementClicks();
		player.displayClientMessage(Component.literal("You've clicked the block for the " + counterBlockEntity.getClicks() + "th time."), true);

		return InteractionResult.SUCCESS;
	}

	@Nullable
	@Override
	public <T extends BlockEntity> BlockEntityTicker<T> getTicker(Level world, BlockState state, BlockEntityType<T> type) {
		return createTickerHelper(type, ModBlockEntities.COUNTER_BLOCK_ENTITY, CounterBlockEntity::tick);
	}
}
```

El registro del tipo de entidad de bloque:

```java
package com.example.docs.block.entity;

import com.example.docs.ExampleMod;
import com.example.docs.block.ModBlocks;
import com.example.docs.block.entity.custom.CounterBlockEntity;
import net.minecraft.core.Registry;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.world.level.block.Block;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.entity.BlockEntityType;

public class ModBlockEntities {
	public static final BlockEntityType<CounterBlockEntity> COUNTER_BLOCK_ENTITY =
			register("counter", CounterBlockEntity::new, ModBlocks.COUNTER_BLOCK);

	private static <T extends BlockEntity> BlockEntityType<T> register(String name,
																	BlockEntityType.BlockEntitySupplier<? extends T> entityFactory,
																	Block... blocks) {
		ResourceLocation id = ResourceLocation.fromNamespaceAndPath(ExampleMod.MOD_ID, name);
		return Registry.register(BuiltInRegistries.BLOCK_ENTITY_TYPE, id, BlockEntityType.Builder.<T>of(entityFactory, blocks).build());
	}

	public static void initialize() {
	}
}
```

La entidad de bloque, con guardado en NBT y un contador por tick:

```java
package com.example.docs.block.entity.custom;

import com.example.docs.block.entity.ModBlockEntities;
import net.minecraft.core.BlockPos;
import net.minecraft.core.HolderLookup;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.world.level.Level;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;

public class CounterBlockEntity extends BlockEntity {
	private int clicks = 0;

	private int ticksSinceLast = 0;

	public CounterBlockEntity(BlockPos pos, BlockState state) {
		super(ModBlockEntities.COUNTER_BLOCK_ENTITY, pos, state);
	}

	public int getClicks() {
		return clicks;
	}

	public void incrementClicks() {
		if (ticksSinceLast < 10) return;
		ticksSinceLast = 0;

		clicks++;
		setChanged();
	}

	@Override
	protected void saveAdditional(CompoundTag nbt, HolderLookup.Provider registryLookup) {
		nbt.putInt("clicks", clicks);

		super.saveAdditional(nbt, registryLookup);
	}

	@Override
	protected void loadAdditional(CompoundTag nbt, HolderLookup.Provider registryLookup) {
		super.loadAdditional(nbt, registryLookup);

		clicks = nbt.getInt("clicks");
	}

	public static void tick(Level world, BlockPos blockPos, BlockState blockState, CounterBlockEntity entity) {
		entity.ticksSinceLast++;
	}
}
```

## 6. Soltar un objeto en el mundo

Fragmento del ejemplo oficial de eventos (`player.level()` es el `Level` del jugador):

```java
ItemStack stack = new ItemStack(Items.DIAMOND);
ItemEntity itemEntity = new ItemEntity(player.level(), sheep.getX(), sheep.getY(), sheep.getZ(), stack);
player.level().addFreshEntity(itemEntity);
```

Imports: `net.minecraft.world.entity.item.ItemEntity`, `net.minecraft.world.item.ItemStack`, `net.minecraft.world.item.Items`.
En el mismo ejemplo aparece `player.getMainHandItem()`, que devuelve el `ItemStack` de la mano principal.

## 7. Comandos

Ver `docs/ExampleModCommands.java` (código oficial): comando simple, con permiso y con argumento.
Un subcomando se encadena con `.then(Commands.literal("sub").executes(...))`.

## 8. Métodos sueltos adicionales

ATENCIÓN: esta sección NO viene de los ejemplos oficiales. Son nombres de Mojang para 1.21.1
escritos de memoria por quien preparó este kit. Si el compilador rechaza alguno, avisa.

- `ItemStack#is(Item)` -> boolean. Ej.: `stack.is(Items.EMERALD)`.
- `ItemStack#isEmpty()` -> boolean.
- `ItemStack#shrink(int)` quita unidades del stack.
- `Item.Properties#stacksTo(int)` tamaño máximo del stack.
- `BlockBehaviour.Properties#strength(float)` dureza del bloque.
- `BlockPos#getX()`, `getY()`, `getZ()` -> int.
- `CommandSourceStack#getPlayerOrException()` -> `ServerPlayer` (lanza `CommandSyntaxException`; la lambda de `executes` puede dejarla pasar).
- `Player#displayClientMessage(Component, boolean)`: con `true` sale en la barra de acción (se ve en la sección 5).

## 9. Archivos de recursos (JSON)

Rutas dentro de `src/main/resources/`. En 1.21.1 las carpetas de datos van en SINGULAR
(`loot_table`, `recipe`); en versiones viejas iban en plural y ya no se leen.

| Qué | Ruta |
|---|---|
| Traducciones | `assets/hucha/lang/en_us.json` y `es_es.json` |
| Estados del bloque | `assets/hucha/blockstates/<bloque>.json` |
| Modelo de bloque | `assets/hucha/models/block/<nombre>.json` |
| Modelo de objeto | `assets/hucha/models/item/<objeto>.json` |
| Botín al romper | `data/hucha/loot_table/blocks/<bloque>.json` |
| Receta | `data/hucha/recipe/<nombre>.json` |

Claves de traducción: `block.<modid>.<nombre>`, `item.<modid>.<nombre>`, y las propias que definas.

Estados del bloque, una entrada por cada valor de la propiedad (ejemplo oficial):

```json
{
  "variants": {
    "activated=false": { "model": "example-mod:block/prismarine_lamp" },
    "activated=true": { "model": "example-mod:block/prismarine_lamp_on" }
  }
}
```

Modelo de bloque cúbico. La textura puede ser una de Minecraft, así no hacen falta imágenes propias:

```json
{
  "parent": "block/cube_all",
  "textures": { "all": "minecraft:block/iron_block" }
}
```

Modelo del objeto de un bloque (apunta al modelo del bloque): `{ "parent": "example-mod:block/counter_block" }`

Modelo de un objeto plano con textura de Minecraft:

```json
{
  "parent": "item/generated",
  "textures": { "layer0": "minecraft:item/snowball" }
}
```

Botín: el bloque se suelta a sí mismo (ejemplo oficial; cambia solo el nombre):

```json
{
  "type": "minecraft:block",
  "pools": [
    {
      "rolls": 1,
      "entries": [ { "type": "minecraft:item", "name": "example-mod:condensed_dirt" } ],
      "conditions": [ { "condition": "minecraft:survives_explosion" } ]
    }
  ]
}
```

Recetas (formato de 1.21.1; escrito de memoria, como la sección 8):

```json
{
  "type": "minecraft:crafting_shaped",
  "category": "misc",
  "pattern": ["AAA", "ABA", "AAA"],
  "key": {
    "A": { "item": "minecraft:stick" },
    "B": { "item": "minecraft:diamond" }
  },
  "result": { "id": "example-mod:cosa", "count": 1 }
}
```

```json
{
  "type": "minecraft:crafting_shapeless",
  "category": "misc",
  "ingredients": [ { "item": "minecraft:stick" }, { "item": "minecraft:diamond" } ],
  "result": { "id": "example-mod:otra_cosa", "count": 1 }
}
```
