import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from appContainer import component
from di import Container
from config.config import Config
from config.keyBindings import KeyBindings
from entity.bearMeat import BearMeat
from entity.chickenMeat import ChickenMeat
from entity.living.bear import Bear
from entity.living.chicken import Chicken
from entity.living.livingEntity import LivingEntity
from entity.living.npc import Npc
from npc.npcManager import NpcManager
from codex.codex import Codex, ENTITY_DISPLAY_NAMES
from codex.codexJsonReaderWriter import CodexJsonReaderWriter
from inventory.inventoryJsonReaderWriter import InventoryJsonReaderWriter
from inventory.inventorySlot import InventorySlot
from jsonPersistence import writeJsonAtomically
from api.restApiServer import RestApiServer
from mapimage.mapImageUpdater import MapImageUpdater
from screen.pickupableEntities import canBePickedUp as _canBePickedUp
from screen.screenType import ScreenType
from screen.worldScreenPersistence import WorldScreenPersistence
from stats.stats import Stats
from ui.energyBar import EnergyBar
from achievements import arcadeBridge
from achievements.achievementRegistry import (
    EVENT_HARVESTED_WHEAT,
    EVENT_RECOVERED_GRAVESTONE,
)
from achievements.achievements import (
    AchievementContext,
    Achievements,
    heldClassNames,
)
from goals.goals import Goals
from goals.goalsJsonReaderWriter import GoalsJsonReaderWriter
from rendering.renderer import Renderer
from rendering.inputSource import InputSource
from rendering.clock import Clock
from rendering.inputEvent import EventType
from rendering.keyCode import KeyCode
from rendering.worldViewSink import WorldViewSink
from entity.grass import Grass
from lib.pyenvlib.grid import Grid
from entity.stone import Stone
from entity.woodFloor import WoodFloor
from entity.stoneFloor import StoneFloor
from lib.pyenvlib.location import Location
from world.room import Room
from world.roomJsonReaderWriter import RoomJsonReaderWriter
from world.roomPreloader import RoomPreloader
from world.tickCounter import TickCounter
from world.dayNightCycle import DayNightCycle
from world.map import Map
from world.startingHomeGenerator import StartingHomeGenerator
from world.lightSources import collectLightSources
from world.worldViewBuilder import WorldViewBuilder
from player.player import Player
from ui.status import Status
from ui.hotbarLayout import (
    HOTBAR_SLOT_SIZE,
    HOTBAR_SLOT_GAP,
    HOTBAR_PADDING,
    HOTBAR_BOTTOM_OFFSET,
)
from ui.hudDragManager import HudDragManager
from entity.caveEntrance import CaveEntrance
from entity.caveLadder import CaveLadder
from entity.chest import Chest
from entity.gravestone import Gravestone
from entity.bed import Bed
from entity.stoneBed import StoneBed
from entity.wheat import Wheat
from entity.wheatSeed import WheatSeed
from entity.youngCrop import YoungCrop
from entity.matureCrop import MatureCrop
from gameLogging.logger import getLogger
from ui import palette
from ui.geometry import Rect

_logger = getLogger(__name__)

MIDDLE_MOUSE_BUTTON = 2

# The deepest cave level the world generates: descending stops here, and so
# does paging the minimap down through the levels.
DEEPEST_Z = -3


# @author Daniel McCoy Stephenson
# @since August 16th, 2022
@component
class WorldScreen:
    # Set in __init__; tests that build a WorldScreen without it get no
    # achievement tracking rather than an AttributeError.
    achievements = None

    def __init__(
        self,
        renderer: Renderer,
        inputSource: InputSource,
        clock: Clock,
        config: Config,
        status: Status,
        tickCounter: TickCounter,
        stats: Stats,
        player: Player,
        container: Container,
        keyBindings: KeyBindings,
    ):
        self.renderer = renderer
        self.inputSource = inputSource
        self.config = config
        self.status = status
        self.tickCounter = tickCounter
        self.stats = stats
        self.player = player
        self.container = container
        self.keyBindings = keyBindings
        self.running = True
        self.showInventory = False
        self.nextScreen = ScreenType.OPTIONS_SCREEN
        self.changeScreen = False
        self.roomJsonReaderWriter = self.container.resolve(RoomJsonReaderWriter)
        self.persistence = self.container.resolve(WorldScreenPersistence)
        self.roomPreloader = self.container.resolve(RoomPreloader)
        self.mapImageUpdater = self.container.resolve(MapImageUpdater)
        self.restApiServer = self.container.resolve(RestApiServer)
        # RFC 0017 stage 2: the frontend's sink (NullWorldViewSink unless a
        # frontend registers one) and the REST server's, which wants a view
        # only while the REST API is running.
        self.worldViewSinks = (
            self.container.resolve(WorldViewSink),
            self.restApiServer.getWorldViewSink(),
        )
        self.worldViewBuilder = self.container.resolve(WorldViewBuilder)
        self.hudDragManager = self.container.resolve(HudDragManager)
        self.codex = self.container.resolve(Codex)
        self.dayNightCycle = self.container.resolve(DayNightCycle)
        self.goals = self.container.resolve(Goals)
        self.goalsJsonReaderWriter = self.container.resolve(GoalsJsonReaderWriter)
        self.achievements = self.container.resolve(Achievements)
        self.deathRespawnTicksRemaining = 0
        self.pausedByFocusLoss = False
        self._frameLightSources = []
        self.minimapScaleFactor = 0.10
        self.minimapX = 5
        self.minimapY = 5
        self._cachedMiniMapImage = None
        self._miniMapLastLoadTick = 0
        # The level the cached minimap image belongs to, so descending or
        # ascending forces a reload of that level's map instead of redrawing
        # the previous level's.
        self._miniMapCachedZ = 0
        # Tracks whether the last minimap-image load failed, so the failure is
        # logged once on the good->failed transition rather than every reload.
        self._miniMapLoadFailed = False
        # The level whose map the minimap shows while the player pages through
        # the other levels; None means "follow the player", which is also what
        # descending, ascending or hiding the minimap restores it to.
        self._miniMapViewZ = None
        self._saveExecutor = ThreadPoolExecutor(
            max_workers=1
        )  # serialize save operations off main thread
        self._saveInProgress = False
        self._saveLock = threading.Lock()
        self._pngSavePending = set()
        self.cursorSlot = InventorySlot()
        self.clock = clock
        self.showHelp = False
        # The chest most recently opened via right-click, and the room it lives
        # in, so the ChestScreen can persist its contents on close.
        self.activeChest = None
        self.activeChestRoom = None
        self._isRunning = False
        self._isCrouching = False
        self.startingHomeGenerator = StartingHomeGenerator()
        self.currentZ = 0
        self.npcManager = NpcManager(config)

    def initialize(self):
        self.map = self.container.resolve(Map)
        self.restApiServer.setMap(self.map)
        self.currentRoom = None
        shouldSaveNewWorld = False

        if os.path.exists(self.config.pathToSaveDirectory + "/playerLocation.json"):
            self.loadPlayerLocationFromFile()

        if self.currentRoom is None:
            self.currentRoom = self.map.getRoom(0, 0)
            if self.currentRoom == -1:
                self.currentRoom = self.map.generateNewRoom(0, 0)
            if self.map.consumeIsNewRoom(0, 0):
                shouldSaveNewWorld = True
                # Brand-new world: build a starting home at the origin and give
                # the player a little food so they don't starve immediately.
                self.stats.incrementRoomsExplored()
                spawnLocation = self.startingHomeGenerator.generate(self.currentRoom)
                self.startingHomeGenerator.grantStartingItems(self.player)
                if spawnLocation != -1:
                    self.currentRoom.addEntityToLocation(self.player, spawnLocation)
                else:
                    self.currentRoom.addEntity(self.player)
                if self.config.npcEnabled:
                    for _ in range(self.config.npcCount):
                        self.npcManager.spawnNpc(
                            self.currentRoom, self.tickCounter.getTick()
                        )
            else:
                self.currentRoom.addEntity(self.player)

        if os.path.exists(self.config.pathToSaveDirectory + "/playerAttributes.json"):
            self.loadPlayerAttributesFromFile()

        if os.path.exists(self.config.pathToSaveDirectory + "/stats.json"):
            self.stats.load()

        if os.path.exists(self.config.pathToSaveDirectory + "/tick.json"):
            self.tickCounter.load()

        if os.path.exists(self.config.pathToSaveDirectory + "/goals.json"):
            self.goals.setCompletedIdentifiers(self.goalsJsonReaderWriter.load())

        if os.path.exists(self.config.pathToSaveDirectory + "/playerInventory.json"):
            self.loadPlayerInventoryFromFile()

        if os.path.exists(self.config.pathToSaveDirectory + "/codex.json"):
            self.loadCodexFromFile()

        self.initializeLocationWidthAndHeight()

        self.roomPreloader.preloadNearbyRooms(
            self.currentRoom.getX(), self.currentRoom.getY(), self.map, self.currentZ
        )

        self.status.set("Entered the world")
        self.energyBar = self.container.resolve(EnergyBar)

        self.discoverEntitiesInRoom()

        if shouldSaveNewWorld:
            self.save()

        # Credit what this world has already done (existing saves included).
        self._updateAchievements(force=True, loaded=True)

        self.hudDragManager.register("hotbar", self._getHotbarDefaultRect)
        self.hudDragManager.register("status", lambda: self.status.getDefaultRect())
        self.hudDragManager.register(
            "energyBar", lambda: self.energyBar.getDefaultRect()
        )
        self.hudDragManager.register("minimap", self._getMinimapDefaultRect)
        screenWidth, screenHeight = self.renderer.getDisplaySize()
        self.hudDragManager.load(Config.readConfigFile(), screenWidth, screenHeight)

        _logger.info(
            "world screen initialized",
            roomX=self.currentRoom.getX(),
            roomY=self.currentRoom.getY(),
        )

    def initializeLocationWidthAndHeight(self):
        gameArea = self.renderer.getGameAreaRect()
        locationWidth = gameArea.width / self.currentRoom.getGrid().getRows()
        locationHeight = gameArea.height / self.currentRoom.getGrid().getColumns()

        locationSizeChanged = (
            not hasattr(self, "locationWidth")
            or not hasattr(self, "locationHeight")
            or self.locationWidth != locationWidth
            or self.locationHeight != locationHeight
        )

        self.locationWidth = locationWidth
        self.locationHeight = locationHeight

        if locationSizeChanged:
            Room._scaledImageCache.clear()

    def updateConfigWindowSize(self):
        w, h = self.renderer.getDisplaySize()
        minSize = self.config.MIN_WINDOW_SIZE
        self.config.displayWidth = max(w, minSize)
        self.config.displayHeight = max(h, minSize)

    def getOrLoadRoom(self, x, y, z=None):
        if z is None:
            z = self.currentZ
        room = self.map.getRoom(x, y, z)
        if room == -1:
            room = self.map.generateNewRoom(x, y, z)
        return room

    def printStatsToConsole(self):
        _logger.info(
            "statistics",
            score=self.stats.getScore(),
            roomsExplored=self.stats.getRoomsExplored(),
            foodEaten=self.stats.getFoodEaten(),
            deaths=self.stats.getNumberOfDeaths(),
        )

    def getLocationOfPlayer(self):
        return self.map.getLocationOfEntity(self.player, self.currentRoom)

    def getLocationDirection(self, direction: int, grid: Grid, location: Location):
        if direction == 0:
            return grid.getUp(location)
        elif direction == 1:
            return grid.getLeft(location)
        elif direction == 2:
            return grid.getDown(location)
        elif direction == 3:
            return grid.getRight(location)
        elif direction == -1:
            return -1

    def getCoordinatesForNewRoomBasedOnPlayerLocationAndDirection(self):
        location = self.getLocationOfPlayer()
        x = self.currentRoom.getX()
        y = self.currentRoom.getY()

        if self.isCorner(location):
            direction = self.player.getDirection()
            if location.getX() == 0 and location.getY() == 0:
                if direction == 0:
                    y -= 1
                elif direction == 1:
                    x -= 1
            elif location.getX() == self.config.gridSize - 1 and location.getY() == 0:
                if direction == 0:
                    y -= 1
                elif direction == 3:
                    x += 1
            elif location.getX() == 0 and location.getY() == self.config.gridSize - 1:
                if direction == 2:
                    y += 1
                elif direction == 1:
                    x -= 1
            elif (
                location.getX() == self.config.gridSize - 1
                and location.getY() == self.config.gridSize - 1
            ):
                if direction == 2:
                    y += 1
                elif direction == 3:
                    x += 1
        else:
            if location.getX() == self.config.gridSize - 1:
                x += 1
            elif location.getX() == 0:
                x -= 1
            elif location.getY() == self.config.gridSize - 1:
                y += 1
            elif location.getY() == 0:
                y -= 1
        return x, y

    def getCoordinatesForNewRoomBasedOnLivingEntityLocation(self, livingEntity):
        locationId = livingEntity.getLocationID()
        location = self.currentRoom.getGrid().getLocation(locationId)

        x = self.currentRoom.getX()
        y = self.currentRoom.getY()
        # Living entities have no facing direction, so corners resolve via the
        # same X-axis-first branches used for edges, i.e. horizontal migration
        # is preferred over vertical when both axes are at an edge.
        if location.getX() == self.config.gridSize - 1:
            x += 1
        elif location.getX() == 0:
            x -= 1
        elif location.getY() == self.config.gridSize - 1:
            y += 1
        elif location.getY() == 0:
            y -= 1
        return x, y

    def isCorner(self, location: Location):
        return (
            (location.getX() == 0 and location.getY() == 0)
            or (location.getX() == self.config.gridSize - 1 and location.getY() == 0)
            or (location.getX() == 0 and location.getY() == self.config.gridSize - 1)
            or (
                location.getX() == self.config.gridSize - 1
                and location.getY() == self.config.gridSize - 1
            )
        )

    def saveCurrentRoomToFile(self):
        self.saveRoomToFile(self.currentRoom)

    def saveRoomToFile(self, room: Room):
        self.persistence.saveRoomToFile(room)

    def saveRoomToFileAsync(self, room: Room):
        """Save a room to file on the background thread (non-blocking).
        Prepares the JSON snapshot on the main thread to avoid dict-iteration
        races, then writes the file in the background."""
        roomPath = self.config.getRoomFilePath(room.getX(), room.getY(), room.getZ())
        try:
            roomJson = self.roomJsonReaderWriter.generateJsonForRoom(room)
        except Exception as e:
            _logger.error("error preparing room snapshot", error=str(e))
            return
        self._saveExecutor.submit(self._writeJsonToFile, roomJson, roomPath)

    def _writeJsonToFile(self, data, path):
        """Write a pre-built JSON dict to disk. Runs on background thread."""
        try:
            writeJsonAtomically(path, data)
        except Exception as e:
            _logger.error("error writing JSON file", error=str(e), path=path)

    def _loadOrGenerateRoom(self, x, y, z=None, updateStats=True):
        if z is None:
            z = self.currentZ
        wasCached = self.map.hasRoom(x, y, z)
        room = self.map.getRoom(x, y, z)
        if room == -1:
            room = self.map.generateNewRoom(x, y, z)
        if updateStats and self.map.consumeIsNewRoom(x, y, z):
            self.status.set("New area discovered")
            self.stats.incrementScore()
            self.stats.incrementRoomsExplored()
        elif updateStats and not wasCached:
            self.status.set("Area loaded")
        return room

    def _calculateTargetLocationForRoomTransition(self, playerLocation):
        targetX = playerLocation.getX()
        targetY = playerLocation.getY()
        minCoord = 0
        maxCoord = self.config.gridSize - 1

        if self.isCorner(playerLocation):
            playerDirection = self.player.getDirection()
            if playerLocation.getX() == 0 and playerLocation.getY() == 0:
                if playerDirection == 0:
                    targetY = maxCoord
                elif playerDirection == 1:
                    targetX = maxCoord
            elif playerLocation.getX() == maxCoord and playerLocation.getY() == 0:
                if playerDirection == 0:
                    targetY = maxCoord
                elif playerDirection == 3:
                    targetX = minCoord
            elif playerLocation.getX() == 0 and playerLocation.getY() == maxCoord:
                if playerDirection == 2:
                    targetY = minCoord
                elif playerDirection == 1:
                    targetX = maxCoord
            elif (
                playerLocation.getX() == maxCoord and playerLocation.getY() == maxCoord
            ):
                if playerDirection == 2:
                    targetY = minCoord
                elif playerDirection == 3:
                    targetX = minCoord
        else:
            if playerLocation.getX() == 0:
                targetX = maxCoord
            elif playerLocation.getX() == maxCoord:
                targetX = minCoord
            elif playerLocation.getY() == 0:
                targetY = maxCoord
            elif playerLocation.getY() == maxCoord:
                targetY = minCoord

        return self.currentRoom.getGrid().getLocationByCoordinates(targetX, targetY)

    def changeRooms(self):
        x, y = self.getCoordinatesForNewRoomBasedOnPlayerLocationAndDirection()

        if self.config.worldBorder != 0 and (
            abs(x) > self.config.worldBorder or abs(y) > self.config.worldBorder
        ):
            self.status.set("Reached world border")
            return

        playerLocation = self.getLocationOfPlayer()
        self.currentRoom.removeEntity(self.player)

        self.currentRoom = self._loadOrGenerateRoom(x, y)

        targetLocation = self._calculateTargetLocationForRoomTransition(playerLocation)
        self.currentRoom.addEntityToLocation(self.player, targetLocation)
        self.initializeLocationWidthAndHeight()

        _logger.info(
            "room transition",
            roomX=self.currentRoom.getX(),
            roomY=self.currentRoom.getY(),
        )

        self.roomPreloader.preloadNearbyRooms(
            self.currentRoom.getX(), self.currentRoom.getY(), self.map, self.currentZ
        )

        self.discoverEntitiesInRoom()

    def movePlayer(self, direction: int):
        if self.player.isCrouching():
            return

        location = self.getLocationOfPlayer()
        newLocation = self.getLocationDirection(
            direction, self.currentRoom.getGrid(), location
        )

        if newLocation == -1:
            self.changeRooms()
            self.save()
            return

        if self.locationContainsSolidEntity(newLocation):
            if self.config.pushableStone and self.tryPushStone(newLocation, direction):
                if self.locationContainsSolidEntity(newLocation):
                    return
            else:
                return

        for entityId in list(newLocation.getEntities().keys()):
            entity = newLocation.getEntity(entityId)
            if isinstance(entity, Bear):
                self.status.set("Killed by " + entity.getName())
                self.player.kill()
                return

        if self.player.needsEnergy():
            for entityId in list(newLocation.getEntities().keys()):
                entity = newLocation.getEntity(entityId)
                if self.player.canEat(entity):
                    newLocation.removeEntity(entity)
                    self.player.addEnergy(entity.getEnergy())

                    self.stats.incrementFoodEaten()

                    self.status.set("Ate " + entity.getName())

                    self.stats.incrementScore()

        location.removeEntity(self.player)
        newLocation.addEntity(self.player)

        self.player.removeEnergy(self.config.playerMovementEnergyCost)
        self.player.setTickLastMoved(self.tickCounter.getTick())

    def canBePickedUp(self, entity):
        return _canBePickedUp(entity)

    def getLocationAndRoomAtMousePosition(self):
        if self.inputSource.supportsTilePicking():
            return self._getLocationAndRoomAtPointedTile()
        x, y = self.inputSource.getMousePosition()
        gameArea = self.renderer.getGameAreaRect()
        if self.config.cameraFollowPlayer:
            playerLocation = self.getLocationOfPlayer()
            playerPixelX = (
                playerLocation.getX() * self.locationWidth + self.locationWidth / 2
            )
            playerPixelY = (
                playerLocation.getY() * self.locationHeight + self.locationHeight / 2
            )
            centerX = gameArea.x + gameArea.width / 2
            centerY = gameArea.y + gameArea.height / 2
            offsetX = centerX - playerPixelX
            offsetY = centerY - playerPixelY
            worldGridX = int((x - offsetX) // self.locationWidth)
            worldGridY = int((y - offsetY) // self.locationHeight)

            gridSize = self.config.gridSize
            roomDX = math.floor(worldGridX / gridSize)
            roomDY = math.floor(worldGridY / gridSize)
            localX = worldGridX - roomDX * gridSize
            localY = worldGridY - roomDY * gridSize

            if roomDX == 0 and roomDY == 0:
                targetRoom = self.currentRoom
            else:
                currentRoomX = self.currentRoom.getX()
                currentRoomY = self.currentRoom.getY()
                targetRoomX = currentRoomX + roomDX
                targetRoomY = currentRoomY + roomDY

                if self.config.worldBorder != 0 and (
                    abs(targetRoomX) > self.config.worldBorder
                    or abs(targetRoomY) > self.config.worldBorder
                ):
                    return (-1, None)
                targetRoom = self.getOrLoadRoom(targetRoomX, targetRoomY)

            location = targetRoom.getGrid().getLocationByCoordinates(localX, localY)
            return (location, targetRoom)
        else:
            gridX = int((x - gameArea.x) // self.locationWidth)
            gridY = int((y - gameArea.y) // self.locationHeight)
            location = self.currentRoom.getGrid().getLocationByCoordinates(gridX, gridY)
            return (location, self.currentRoom)

    def _getLocationAndRoomAtPointedTile(self):
        # The opt-in 3D view raycasts the pointer itself and reports the world
        # tile under it (Preponderous RFC 0021). From the world tile on, this
        # is the same arithmetic, border check and room lookup as the
        # follow-camera branch of the 2D path above, so both resolve the same
        # (location, room) for the same tile.
        pointed = self.inputSource.getPointedTile()
        if pointed is None:
            return (-1, None)
        worldGridX, worldGridY, z = pointed
        if z != self.currentZ:
            return (-1, None)
        gridSize = self.config.gridSize
        targetRoomX = math.floor(worldGridX / gridSize)
        targetRoomY = math.floor(worldGridY / gridSize)
        localX = worldGridX - targetRoomX * gridSize
        localY = worldGridY - targetRoomY * gridSize
        if (
            targetRoomX == self.currentRoom.getX()
            and targetRoomY == self.currentRoom.getY()
        ):
            targetRoom = self.currentRoom
        else:
            if self.config.worldBorder != 0 and (
                abs(targetRoomX) > self.config.worldBorder
                or abs(targetRoomY) > self.config.worldBorder
            ):
                return (-1, None)
            targetRoom = self.getOrLoadRoom(targetRoomX, targetRoomY)
        location = targetRoom.getGrid().getLocationByCoordinates(localX, localY)
        return (location, targetRoom)

    def getLocationAtMousePosition(self):
        location, room = self.getLocationAndRoomAtMousePosition()
        return location

    def isLocationTooFar(self, targetLocation, targetRoom):
        distanceLimit = self.config.playerInteractionDistanceLimit
        playerLocation = self.getLocationOfPlayer()
        gridSize = self.config.gridSize
        worldTargetX = targetRoom.getX() * gridSize + targetLocation.getX()
        worldTargetY = targetRoom.getY() * gridSize + targetLocation.getY()
        worldPlayerX = self.currentRoom.getX() * gridSize + playerLocation.getX()
        worldPlayerY = self.currentRoom.getY() * gridSize + playerLocation.getY()
        return (
            abs(worldTargetX - worldPlayerX) > distanceLimit
            or abs(worldTargetY - worldPlayerY) > distanceLimit
        )

    def _tryHarvestCrop(self, targetLocation, targetRoom):
        """Check for crop interactions. Returns True if a crop was found (harvested or not ready)."""
        for entityId in list(reversed(targetLocation.getEntities())):
            entity = targetLocation.getEntity(entityId)
            if isinstance(entity, YoungCrop):
                self.status.set("Crop is not ready")
                return True
            if isinstance(entity, MatureCrop):
                wheat = Wheat()
                if not self.player.getInventory().placeIntoFirstAvailableInventorySlot(
                    wheat
                ):
                    self.status.set("Inventory full", duration=150)
                    return True
                targetRoom.removeEntity(entity)
                self.status.set("Harvested Wheat")
                self._noteAchievementEvent(EVENT_HARVESTED_WHEAT)
                self.player.removeEnergy(self.config.playerInteractionEnergyCost)
                self.player.setTickLastGathered(self.tickCounter.getTick())
                return True
        return False

    def executeGatherAction(self):
        targetLocation, targetRoom = self.getLocationAndRoomAtMousePosition()
        if targetLocation == -1:
            self.status.set("Nothing to pick up here")
            return
        if self.isLocationTooFar(targetLocation, targetRoom):
            self.status.set("Too far away", duration=150)
            return
        self._executeGatherAt(targetLocation, targetRoom)

    def _lookAtFacingTile(self):
        location = self.getLocationInFrontOfPlayer()
        if location == -1:
            self.status.set("Nothing ahead")
            return
        entities = [location.getEntity(eid).getName() for eid in location.getEntities()]
        if entities:
            self.status.set("Ahead: " + ", ".join(entities))
        else:
            self.status.set("Nothing notable ahead")

    def _locationHasSomethingToGather(self, location):
        """Return True if _executeGatherAt would find something at this location."""
        if location == -1:
            return False
        for entityId in location.getEntities():
            entity = location.getEntity(entityId)
            if isinstance(entity, (YoungCrop, MatureCrop)):
                return True
            if self.canBePickedUp(entity):
                return True
            if (
                isinstance(entity, Chest)
                and entity.getStoredInventory().getNumItems() > 0
            ):
                return True
        return False

    def executeGatherAtFront(self):
        facingLocation = self.getLocationInFrontOfPlayer()
        if self._locationHasSomethingToGather(facingLocation):
            self._executeGatherAt(facingLocation, self.currentRoom)
            return
        # Nothing pickable in front — try the player's own tile so items
        # on the same cell can be picked up without needing to face away.
        playerLocation = self.getLocationOfPlayer()
        if playerLocation == -1:
            self.status.set("Nothing to pick up here")
            return
        self._executeGatherAt(playerLocation, self.currentRoom)

    def _executeGatherAt(self, targetLocation, targetRoom):
        if self._tryHarvestCrop(targetLocation, targetRoom):
            return

        toRemove = None
        for entityId in list(reversed(targetLocation.getEntities())):
            entity = targetLocation.getEntity(entityId)
            if self.canBePickedUp(entity):
                toRemove = entity
                break

        if toRemove is None:
            nonEmptyChestPresent = any(
                isinstance(targetLocation.getEntity(entityId), Chest)
                and targetLocation.getEntity(entityId)
                .getStoredInventory()
                .getNumItems()
                > 0
                for entityId in targetLocation.getEntities()
            )
            if nonEmptyChestPresent:
                self.status.set("Empty the chest before picking it up")
            else:
                self.status.set("Nothing to pick up here")
            return

        if not self.player.getInventory().placeIntoFirstAvailableInventorySlot(
            toRemove
        ):
            self.status.set("Inventory full", duration=150)
            return
        targetRoom.removeEntity(toRemove)
        if isinstance(toRemove, LivingEntity):
            targetRoom.removeLivingEntity(toRemove)
        self.status.set("Picked up " + toRemove.getName())
        arcadeBridge.reached("first-pickup")
        self.player.removeEnergy(self.config.playerInteractionEnergyCost)
        self.player.setTickLastGathered(self.tickCounter.getTick())

    def getLocationInFrontOfPlayer(self):
        lastDirectionPlayerWasFacing = self.player.getLastDirection()
        directionPlayerIsFacing = self.player.getDirection()
        direction = lastDirectionPlayerWasFacing
        if direction == -1:
            # player was standing still
            direction = directionPlayerIsFacing
        playerLocation = self.getLocationOfPlayer()
        return self.getLocationDirection(
            direction, self.currentRoom.grid, playerLocation
        )

    def locationContainsSolidEntity(self, location):
        for entityId in list(location.getEntities().keys()):
            entity = location.getEntity(entityId)
            if entity.isSolid():
                return True
        return False

    def locationContainsFloor(self, location):
        for entityId in list(location.getEntities().keys()):
            entity = location.getEntity(entityId)
            if isinstance(entity, (WoodFloor, StoneFloor)):
                return True
        return False

    def tryPushStone(self, location, direction):
        stoneEntity = None
        for entityId in list(location.getEntities().keys()):
            entity = location.getEntity(entityId)
            if isinstance(entity, Stone):
                stoneEntity = entity
                break

        if stoneEntity is None:
            return False

        pushDestination = self.getLocationDirection(
            direction, self.currentRoom.getGrid(), location
        )

        if pushDestination == -1:
            # stone is at a room border, try to push into adjacent room
            return self.tryPushStoneToAdjacentRoom(stoneEntity, location, direction)

        if self.locationContainsSolidEntity(pushDestination):
            return False

        location.removeEntity(stoneEntity)
        pushDestination.addEntity(stoneEntity)
        return True

    def tryPushStoneToAdjacentRoom(self, stoneEntity, location, direction):
        roomX = self.currentRoom.getX()
        roomY = self.currentRoom.getY()
        if direction == 0:
            roomY -= 1
        elif direction == 1:
            roomX -= 1
        elif direction == 2:
            roomY += 1
        elif direction == 3:
            roomX += 1

        if self.config.worldBorder != 0 and (
            abs(roomX) > self.config.worldBorder or abs(roomY) > self.config.worldBorder
        ):
            return False

        adjacentRoom = self.getOrLoadRoom(roomX, roomY)

        maxCoord = self.config.gridSize - 1
        targetX = location.getX()
        targetY = location.getY()
        if direction == 0:
            targetY = maxCoord
        elif direction == 1:
            targetX = maxCoord
        elif direction == 2:
            targetY = 0
        elif direction == 3:
            targetX = 0

        targetLocation = adjacentRoom.getGrid().getLocationByCoordinates(
            targetX, targetY
        )

        if targetLocation == -1:
            return False

        if self.locationContainsSolidEntity(targetLocation):
            return False

        location.removeEntity(stoneEntity)
        targetLocation.addEntity(stoneEntity)
        self.saveRoomToFileAsync(adjacentRoom)
        return True

    def executePlaceAction(self):
        targetLocation, targetRoom = self.getLocationAndRoomAtMousePosition()
        if targetLocation == -1:
            self.status.set("Cannot place here", duration=150)
            return
        if targetLocation == -2:
            self.status.set("Stop moving to place items", duration=150)
            return
        if self.isLocationTooFar(targetLocation, targetRoom):
            self.status.set("Too far away", duration=150)
            return
        self._executePlaceAt(targetLocation, targetRoom)

    def executePlaceAtFront(self):
        targetLocation = self.getLocationInFrontOfPlayer()
        if targetLocation == -1:
            self.status.set("Cannot place here", duration=150)
            return
        self._executePlaceAt(targetLocation, self.currentRoom)

    def _executePlaceAt(self, targetLocation, targetRoom):
        # Check for special interactions before checking solid/blocked
        for entityId in list(targetLocation.getEntities().keys()):
            entity = targetLocation.getEntity(entityId)
            if isinstance(entity, Chest):
                self._openChest(entity, targetRoom)
                return
            if isinstance(entity, Gravestone):
                self._interactWithGravestone(entity, targetRoom, targetLocation)
                return
            if isinstance(entity, CaveEntrance):
                self._descend()
                return
            if isinstance(entity, CaveLadder):
                self._ascend()
                return
            if isinstance(entity, (Bed, StoneBed)):
                self._sleepInBed(entity)
                return

        if self.player.getInventory().getNumTakenInventorySlots() == 0:
            self.status.set("No items to place", duration=150)
            return

        if self.locationContainsSolidEntity(targetLocation):
            self.status.set("Location is blocked", duration=150)
            return

        for entityId in list(targetLocation.getEntities().keys()):
            entity = targetLocation.getEntity(entityId)
            if isinstance(entity, LivingEntity):
                self.status.set("Blocked by " + entity.getName(), duration=150)
                return

        inventorySlot = self.player.getInventory().getSelectedInventorySlot()
        if inventorySlot.isEmpty():
            firstKey = self.keyBindings.getKeyName("hotbar_1").upper()
            zeroKey = self.keyBindings.getKeyName("hotbar_0").upper()
            self.status.set(f"Select an item first ({firstKey}-{zeroKey})")
            return

        selectedItem = inventorySlot.getContents()[0]
        if isinstance(selectedItem, WheatSeed):
            self._plantWheatSeed(targetLocation, targetRoom)
            return

        isFloor = isinstance(selectedItem, (WoodFloor, StoneFloor))
        if isFloor and self.locationContainsFloor(targetLocation):
            self.status.set("A floor is already here")
            return

        self.player.removeEnergy(self.config.playerInteractionEnergyCost)
        toPlace = self.player.getInventory().removeSelectedItem()

        if toPlace == -1:
            return

        targetRoom.addEntityToLocation(toPlace, targetLocation)
        if isinstance(toPlace, LivingEntity):
            targetRoom.addLivingEntity(toPlace)
        self.status.set("Placed " + toPlace.getName())
        self._noteAchievementEvent("placed:" + toPlace.__class__.__name__)
        self.player.setTickLastPlaced(self.tickCounter.getTick())

    def _plantWheatSeed(self, targetLocation, targetRoom):
        for entityId in list(targetLocation.getEntities().keys()):
            entity = targetLocation.getEntity(entityId)
            if isinstance(entity, (YoungCrop, MatureCrop)):
                self.status.set("A crop is already growing here")
                return
        hasGrass = False
        for entityId in list(targetLocation.getEntities().keys()):
            entity = targetLocation.getEntity(entityId)
            if isinstance(entity, Grass):
                hasGrass = True
                break
        if not hasGrass:
            self.status.set("Must plant on grass")
            return
        self.player.removeEnergy(self.config.playerInteractionEnergyCost)
        for entityId in list(targetLocation.getEntities().keys()):
            entity = targetLocation.getEntity(entityId)
            if isinstance(entity, Grass):
                targetLocation.removeEntity(entity)
                break
        self.player.getInventory().removeSelectedItem()
        youngCrop = YoungCrop(self.tickCounter.getTick())
        targetRoom.addEntityToLocation(youngCrop, targetLocation)
        self.status.set("Planted Wheat Seed")
        self.player.setTickLastPlaced(self.tickCounter.getTick())

    def _openChest(self, chest, targetRoom):
        self.returnCursorSlotToInventory()
        self.activeChest = chest
        self.activeChestRoom = targetRoom
        self.nextScreen = ScreenType.CHEST_SCREEN
        self.changeScreen = True

    def getActiveChest(self):
        return self.activeChest

    def saveActiveChestRoom(self):
        if self.activeChestRoom is not None:
            self.saveRoomToFileAsync(self.activeChestRoom)

    def _sleepInBed(self, bed):
        if isinstance(bed, StoneBed):
            self.player.addEnergy(50)
            self.status.set("Rested on the Stone Bed")
        else:
            self.player.setEnergy(100)
            self.status.set("Slept in the Bed")

    def _interactWithGravestone(self, gravestone, targetRoom, targetLocation):
        storedInventory = gravestone.getStoredInventory()
        # Collect all items to transfer
        itemsToTransfer = []
        for slot in storedInventory.getInventorySlots():
            if slot.isEmpty():
                continue
            for item in list(slot.getContents()):
                itemsToTransfer.append(item)

        # Pre-check capacity: simulate placement to ensure all items fit
        if not self._inventoryCanFitAll(self.player.getInventory(), itemsToTransfer):
            self.status.set("Inventory full", duration=150)
            return

        # All items fit — transfer atomically
        for item in itemsToTransfer:
            self.player.getInventory().placeIntoFirstAvailableInventorySlot(item)
        targetRoom.removeEntity(gravestone)
        self.status.set("Retrieved items from Gravestone")
        self._noteAchievementEvent(EVENT_RECOVERED_GRAVESTONE)

    def _inventoryCanFitAll(self, inventory, items):
        """Return True if all items can be placed into inventory without overflow."""
        # Available space in existing non-empty slots keyed by item name
        slotSpace = {}
        freeSlots = 0
        maxStack = 20
        for slot in inventory.getInventorySlots():
            maxStack = slot.getMaxStackSize()
            if slot.isEmpty():
                freeSlots += 1
            else:
                name = slot.getContents()[0].getName()
                available = maxStack - slot.getNumItems()
                if available > 0:
                    slotSpace[name] = slotSpace.get(name, 0) + available
        for item in items:
            name = item.getName()
            if slotSpace.get(name, 0) > 0:
                slotSpace[name] -= 1
            elif freeSlots > 0:
                freeSlots -= 1
                # Opening a new slot gives (maxStack - 1) additional spaces
                slotSpace[name] = slotSpace.get(name, 0) + (maxStack - 1)
            else:
                return False
        return True

    def _setFacingTileHint(self):
        """Show a contextual status hint when facing an interactive entity."""
        loc = self.getLocationInFrontOfPlayer()
        if loc == -1:
            return
        for entity in loc.getEntities().values():
            if isinstance(entity, CaveEntrance):
                placeKey = self.keyBindings.getKeyName("place").upper()
                self.status.setHint(f"Cave Entrance — press {placeKey} to descend")
                return
            if isinstance(entity, CaveLadder):
                placeKey = self.keyBindings.getKeyName("place").upper()
                self.status.setHint(f"Ladder — press {placeKey} to ascend")
                return

    def _descend(self):
        """Move the player one level deeper (z − 1) into the cave below."""
        if self.currentZ <= DEEPEST_Z:
            self.status.set("Too deep — no way further down", duration=150)
            return
        self.currentRoom.removeEntity(self.player)
        self.currentZ -= 1
        self._miniMapViewZ = None
        self.currentRoom = self._loadOrGenerateRoom(
            self.currentRoom.getX(), self.currentRoom.getY(), z=self.currentZ
        )
        self._placePlayerAtCaveEntry()
        self.initializeLocationWidthAndHeight()
        depth = abs(self.currentZ)
        self.status.set(f"Descended to depth {depth}")
        _logger.info("player descended", z=self.currentZ)
        self.roomPreloader.preloadNearbyRooms(
            self.currentRoom.getX(), self.currentRoom.getY(), self.map, self.currentZ
        )
        self.discoverEntitiesInRoom()
        self.save()

    def _ascend(self):
        """Move the player one level up (z + 1) toward the surface."""
        if self.currentZ >= 0:
            self.status.set("Already at the surface")
            return
        self.currentRoom.removeEntity(self.player)
        self.currentZ += 1
        self._miniMapViewZ = None
        self.currentRoom = self._loadOrGenerateRoom(
            self.currentRoom.getX(), self.currentRoom.getY(), z=self.currentZ
        )
        self._placePlayerAtCaveEntry()
        self.initializeLocationWidthAndHeight()
        if self.currentZ == 0:
            self.status.set("Returned to the surface")
        else:
            self.status.set(f"Ascended to depth {abs(self.currentZ)}")
        _logger.info("player ascended", z=self.currentZ)
        self.roomPreloader.preloadNearbyRooms(
            self.currentRoom.getX(), self.currentRoom.getY(), self.map, self.currentZ
        )
        self.discoverEntitiesInRoom()
        self.save()

    def _placePlayerAtCaveEntry(self):
        centre = self.config.gridSize // 2
        targetLocation = self.currentRoom.getGrid().getLocationByCoordinates(
            centre, centre
        )
        if targetLocation != -1 and not self.locationContainsSolidEntity(
            targetLocation
        ):
            self.currentRoom.addEntityToLocation(self.player, targetLocation)
            return
        loc = self._findFirstOpenLocation(self.currentRoom)
        if loc is not None:
            self.currentRoom.addEntityToLocation(self.player, loc)
        else:
            self.currentRoom.addEntity(self.player)

    def _findFirstOpenLocation(self, room):
        for locationId in room.getGrid().getLocations():
            location = room.getGrid().getLocation(locationId)
            if not self.locationContainsSolidEntity(location):
                return location
        return None

    def changeSelectedInventorySlot(self, index):
        self.player.getInventory().setSelectedInventorySlotIndex(index)
        inventorySlot = self.player.getInventory().getSelectedInventorySlot()
        if inventorySlot.isEmpty():
            self.status.set("Empty slot")
            return
        item = inventorySlot.getContents()[0]
        self.status.set("Selected " + item.getName())

    def _handleMovementKey(self, direction):
        # The opt-in 3D view reports how far its camera is turned, in quarter
        # turns, so "up" moves away from the camera; every 2D frontend reports
        # 0. Only the grid direction changes, never the move rules.
        direction = (direction + self.inputSource.getMovementRotation()) % 4
        self.player.setDirection(direction)
        if self.checkPlayerMovementCooldown(self.player.getTickLastMoved()):
            self.movePlayer(self.player.direction)

    def _handleHotbarKey(self, key):
        kb = self.keyBindings
        hotbarKeys = [
            (kb.getKey("hotbar_1"), 0),
            (kb.getKey("hotbar_2"), 1),
            (kb.getKey("hotbar_3"), 2),
            (kb.getKey("hotbar_4"), 3),
            (kb.getKey("hotbar_5"), 4),
            (kb.getKey("hotbar_6"), 5),
            (kb.getKey("hotbar_7"), 6),
            (kb.getKey("hotbar_8"), 7),
            (kb.getKey("hotbar_9"), 8),
            (kb.getKey("hotbar_0"), 9),
        ]
        for hotbarKey, index in hotbarKeys:
            if key == hotbarKey:
                self.changeSelectedInventorySlot(index)
                return True
        return False

    def handleKeyDownEvent(self, key):
        kb = self.keyBindings
        if key == KeyCode.ESCAPE:
            if self.showHelp:
                self.showHelp = False
                return
            self.nextScreen = ScreenType.OPTIONS_SCREEN
            self.changeScreen = True
        elif key == kb.getKey("move_up") or key == kb.getKey("alt_move_up"):
            self._handleMovementKey(0)
        elif key == kb.getKey("move_left") or key == kb.getKey("alt_move_left"):
            self._handleMovementKey(1)
        elif key == kb.getKey("move_down") or key == kb.getKey("alt_move_down"):
            self._handleMovementKey(2)
        elif key == kb.getKey("move_right") or key == kb.getKey("alt_move_right"):
            self._handleMovementKey(3)
        elif key == kb.getKey("screenshot") or key == kb.getKey("alt_screenshot"):
            result = self.renderer.captureScreenshot()
            self.status.set(
                "Screenshot saved"
                if result
                else "Screenshots not supported in this mode"
            )
        elif key == kb.getKey("run"):
            self.player.setMovementSpeed(
                self.player.getMovementSpeed() * self.config.runSpeedFactor
            )
        elif key == kb.getKey("crouch"):
            self.player.setCrouching(True)
        elif key == kb.getKey("run_toggle"):
            if self._isRunning:
                self.player.setMovementSpeed(
                    self.player.getMovementSpeed() / self.config.runSpeedFactor
                )
                self._isRunning = False
                self.status.set("Run: OFF")
            else:
                self.player.setMovementSpeed(
                    self.player.getMovementSpeed() * self.config.runSpeedFactor
                )
                self._isRunning = True
                self.status.set("Run: ON")
        elif key == kb.getKey("crouch_toggle"):
            self._isCrouching = not self._isCrouching
            self.player.setCrouching(self._isCrouching)
            self.status.set("Crouch: " + ("ON" if self._isCrouching else "OFF"))
        elif key == kb.getKey("inventory"):
            self.switchToInventoryScreen()
            if self.player.isGathering():
                self.player.setGathering(False)
            if self.player.isPlacing():
                self.player.setPlacing(False)
        elif not self._handleHotbarKey(key):
            self._handleUtilityKey(key, kb)

    def _handleUtilityKey(self, key, kb):
        if key == kb.getKey("toggle_debug") or key == kb.getKey("alt_toggle_debug"):
            self.config.debug = not self.config.debug
            self.status.set("Debug info " + ("ON" if self.config.debug else "OFF"))
        elif key == kb.getKey("toggle_minimap"):
            self.config.showMiniMap = not self.config.showMiniMap
            if not self.config.showMiniMap:
                # Hiding the minimap discards the paged-to level, so bringing it
                # back always starts on the level the player is standing on.
                self._miniMapViewZ = None
            self.status.set("Minimap " + ("ON" if self.config.showMiniMap else "OFF"))
        elif key == kb.getKey("minimap_level_up") or key == kb.getKey(
            "alt_minimap_level_up"
        ):
            self._pageMiniMapLevel(1)
        elif key == kb.getKey("minimap_level_down") or key == kb.getKey(
            "alt_minimap_level_down"
        ):
            self._pageMiniMapLevel(-1)
        elif key == kb.getKey("minimap_level_reset") or key == kb.getKey(
            "alt_minimap_level_reset"
        ):
            self._resetMiniMapLevel()
        elif key == kb.getKey("minimap_zoom_in"):
            if self.minimapScaleFactor < 1.0:
                self.minimapScaleFactor = min(1.0, self.minimapScaleFactor + 0.1)
            else:
                self.status.set("Minimap at maximum size")
        elif key == kb.getKey("minimap_zoom_out"):
            # Floor at the default 0.1 so the minimap can't be shrunk away to
            # nothing, and tell the player when they've hit the limit.
            if self.minimapScaleFactor > 0.1:
                self.minimapScaleFactor = max(0.1, self.minimapScaleFactor - 0.1)
            else:
                self.status.set("Minimap at minimum size")
        elif key == kb.getKey("toggle_camera_follow"):
            self.config.cameraFollowPlayer = not self.config.cameraFollowPlayer
            self.status.set(
                "Camera follow " + ("ON" if self.config.cameraFollowPlayer else "OFF")
            )
        elif key == kb.getKey("toggle_help") or key == kb.getKey("alt_toggle_help"):
            self.showHelp = not self.showHelp
        elif key == kb.getKey("look"):
            self._lookAtFacingTile()
        elif key == kb.getKey("gather"):
            if self.checkPlayerGatherCooldown(self.player.getTickLastGathered()):
                self.executeGatherAtFront()
        elif key == kb.getKey("place"):
            if self.checkPlayerPlaceCooldown(self.player.getTickLastPlaced()):
                self.executePlaceAtFront()
        elif key == kb.getKey("codex"):
            self.nextScreen = ScreenType.CODEX_SCREEN
            self.changeScreen = True
        elif key == kb.getKey("toggle_npc_mode") or key == kb.getKey(
            "alt_toggle_npc_mode"
        ):
            self.npcManager.toggleMode()
            self.status.set("NPC mode: " + self.npcManager.getModeDisplay())
        elif key == kb.getKey("hotbar_cycle_left"):
            current = self.player.getInventory().getSelectedInventorySlotIndex()
            self.changeSelectedInventorySlot((current - 1) % 10)
        elif key == kb.getKey("hotbar_cycle_right"):
            current = self.player.getInventory().getSelectedInventorySlotIndex()
            self.changeSelectedInventorySlot((current + 1) % 10)

    def handleKeyUpEvent(self, key):
        kb = self.keyBindings
        if (
            key == kb.getKey("move_up") or key == kb.getKey("alt_move_up")
        ) and self.player.getDirection() == 0:
            self.player.setDirection(-1)
        elif (
            key == kb.getKey("move_left") or key == kb.getKey("alt_move_left")
        ) and self.player.getDirection() == 1:
            self.player.setDirection(-1)
        elif (
            key == kb.getKey("move_down") or key == kb.getKey("alt_move_down")
        ) and self.player.getDirection() == 2:
            self.player.setDirection(-1)
        elif (
            key == kb.getKey("move_right") or key == kb.getKey("alt_move_right")
        ) and self.player.getDirection() == 3:
            self.player.setDirection(-1)
        elif key == kb.getKey("run"):
            self.player.setMovementSpeed(
                self.player.getMovementSpeed() / self.config.runSpeedFactor
            )
        elif key == kb.getKey("crouch"):
            self.player.setCrouching(False)

    def respawnPlayer(self):
        playerLocationId = self.player.getLocationID()
        playerLocation = self.currentRoom.getGrid().getLocation(playerLocationId)

        # Collect all items into a gravestone at the player's location
        gravestone = Gravestone()
        hasItems = False
        for inventorySlot in self.player.getInventory().getInventorySlots():
            if inventorySlot.isEmpty():
                continue
            for item in inventorySlot.getContents():
                gravestone.getStoredInventory().placeIntoFirstAvailableInventorySlot(
                    item
                )
                hasItems = True
        self.player.getInventory().clear()

        if hasItems:
            self.currentRoom.addEntityToLocation(gravestone, playerLocation)

        self.currentRoom.removeEntity(self.player)
        self.map.getRoom(0, 0).addEntity(self.player)

        self.save()

        self.currentRoom = self.map.getRoom(0, 0)
        self.player.energy = self.player.targetEnergy
        if self._isRunning:
            self.player.setMovementSpeed(
                self.player.getMovementSpeed() / self.config.runSpeedFactor
            )
            self._isRunning = False
        if self._isCrouching:
            self.player.setCrouching(False)
            self._isCrouching = False
        self.status.set("Respawned")
        self.player.setTickCreated(self.tickCounter.getTick())

    def _checkCooldown(self, tickToCheck, speed):
        ticksPerSecond = self.config.ticksPerSecond
        return tickToCheck + ticksPerSecond / speed < self.tickCounter.getTick()

    def checkPlayerMovementCooldown(self, tickToCheck):
        return self._checkCooldown(tickToCheck, self.player.getMovementSpeed())

    def checkPlayerGatherCooldown(self, tickToCheck):
        return self._checkCooldown(tickToCheck, self.player.getGatherSpeed())

    def checkPlayerPlaceCooldown(self, tickToCheck):
        return self._checkCooldown(tickToCheck, self.player.getPlaceSpeed())

    def eatFoodInInventory(self):
        for itemSlot in self.player.getInventory().getInventorySlots():
            if itemSlot.isEmpty():
                continue
            item = itemSlot.getContents()[0]
            if self.player.canEat(item) and item.getEnergy() > 0:
                self.player.addEnergy(item.getEnergy())
                self.player.getInventory().removeByItem(item)
                self.stats.incrementFoodEaten()

                self.status.set("Ate " + item.getName() + " from inventory")

                self.stats.incrementScore()
                return

    def handlePlayerActions(self):
        if self.player.isMoving() and self.checkPlayerMovementCooldown(
            self.player.getTickLastMoved()
        ):
            self.movePlayer(self.player.direction)

        if self.player.isGathering() and self.checkPlayerGatherCooldown(
            self.player.getTickLastGathered()
        ):
            self.executeGatherAction()
        elif self.player.isPlacing() and self.checkPlayerPlaceCooldown(
            self.player.getTickLastPlaced()
        ):
            self.executePlaceAction()

        if self.player.needsEnergy() and self.config.autoEatFoodInInventory:
            self.eatFoodInInventory()

    def removeEnergyAndCheckForPlayerDeath(self):
        self.player.removeEnergy(self.config.energyDepletionRate)
        if self.player.getEnergy() < self.player.getTargetEnergy() * 0.10:
            self.status.set("Low on energy!", duration=150)
        if self.player.isDead() and self.deathRespawnTicksRemaining == 0:
            self.status.set("You died! Respawning...")
            self.stats.setScore(math.floor(self.stats.getScore() * 0.9))
            self.stats.incrementNumberOfDeaths()
            self.deathRespawnTicksRemaining = max(
                1, int(self.config.ticksPerSecond * 3)
            )

    def switchToInventoryScreen(self):
        self.returnCursorSlotToInventory()
        self.nextScreen = ScreenType.INVENTORY_SCREEN
        self.changeScreen = True

    def getCurrentRoomImagePath(self):
        """Return where the current room's capture lives. The level is part of
        the name so a cave room never overwrites the surface room above it."""
        return self.mapImageUpdater.getRoomImagePath(
            self.currentRoom.getX(), self.currentRoom.getY(), self.currentZ
        )

    def isCurrentRoomSavedAsPNG(self):
        return os.path.isfile(self.getCurrentRoomImagePath())

    def saveCurrentRoomAsPNG(self):
        roomKey = (
            self.currentRoom.getX(),
            self.currentRoom.getY(),
            self.currentZ,
        )
        if roomKey in self._pngSavePending:
            return

        os.makedirs(self.mapImageUpdater.getRoomImagesDirectoryPath(), exist_ok=True)

        locationOfPlayer = self.currentRoom.getGrid().getLocation(
            self.player.getLocationID()
        )
        self.currentRoom.removeEntity(self.player)

        # render the room onto a clean off-screen surface so the day/night
        # overlay (and any other display artefacts) are not captured
        gameArea = self.renderer.getGameAreaRect()
        size = (int(gameArea.width), int(gameArea.height))
        offscreen = self.renderer.createSurface(size)
        originalTarget = self.renderer.getRenderTarget()
        try:
            self.renderer.setRenderTarget(offscreen)
            self.renderer.clearScreen(self.currentRoom.getBackgroundColor())
            self.currentRoom.draw(self.locationWidth, self.locationHeight)
        finally:
            self.renderer.setRenderTarget(originalTarget)

        path = self.getCurrentRoomImagePath()
        self._pngSavePending.add(roomKey)
        self._saveExecutor.submit(self._saveSurfaceToDisk, offscreen, path, roomKey)

        self.currentRoom.addEntityToLocation(self.player, locationOfPlayer)

    def _saveSurfaceToDisk(self, surface, path, roomKey):
        """Save a rendered surface to disk. Runs on a background thread.
        Acquires roompngsLock to avoid racing with clearRoomImages()."""
        try:
            with self.mapImageUpdater.roompngsLock:
                self.renderer.saveImage(surface, path)
        except Exception as e:
            _logger.error("error saving room PNG", error=str(e), path=path)
        finally:
            self._pngSavePending.discard(roomKey)

    def getMiniMapDisplayZ(self):
        """The level whose map the minimap is showing. Equal to the player's own
        level unless they have paged the minimap to another one."""
        if self._miniMapViewZ is None:
            return self.currentZ
        return self._miniMapViewZ

    def _describeLevel(self, z):
        """Human-readable name for a level, for minimap captions and status."""
        if z == 0:
            return "surface"
        return f"cave level {abs(z)}"

    def _getMiniMapResetKeyName(self):
        """Name of the key that returns the minimap to the player's own level.
        Home cannot be typed in a terminal, so text mode is told the ASCII
        alternate instead."""
        isTextMode = not self.renderer.supportsImageLoading()
        resetAction = "alt_minimap_level_reset" if isTextMode else "minimap_level_reset"
        return self.keyBindings.getKeyName(resetAction).upper()

    def _setMiniMapViewZ(self, z):
        """Point the minimap at level ``z``, and report it in the status bar."""
        # Storing None for the player's own level keeps a later descent or
        # ascent from leaving the minimap pinned to the level just left.
        self._miniMapViewZ = None if z == self.currentZ else z
        description = self._describeLevel(z)
        if z == self.currentZ:
            self.status.set(f"Map: {description} (your level)")
        else:
            returnKey = self._getMiniMapResetKeyName()
            self.status.set(f"Map: {description} — {returnKey} to return")

    def _buildMiniMapViewLabel(self):
        """Caption marking the minimap as showing a level other than the one the
        player stands on, or None when it shows their own level."""
        displayZ = self.getMiniMapDisplayZ()
        if displayZ == self.currentZ:
            return None
        return (
            f"Viewing {self._describeLevel(displayZ)} — "
            f"{self._getMiniMapResetKeyName()} to return"
        )

    def _isMiniMapVisible(self):
        """Whether a minimap is actually on screen. Mirrors the two branches of
        the draw call in ``drawWorldScreen``: the text minimap is drawn even
        while the toggle is off, so the toggle alone does not answer this."""
        if self.config.showMiniMap and self.minimapScaleFactor > 0:
            return True
        return not self.renderer.supportsImageLoading()

    def _pageMiniMapLevel(self, delta):
        """Show the map of the level ``delta`` levels above (+1) or below (-1)
        the one currently displayed, without moving the player."""
        if not self._isMiniMapVisible():
            self.status.set("Minimap is off")
            return
        target = self.getMiniMapDisplayZ() + delta
        if target > 0:
            self.status.set("Map already at the surface")
            return
        if target < DEEPEST_Z:
            self.status.set(f"Map already at {self._describeLevel(DEEPEST_Z)}")
            return
        self._setMiniMapViewZ(target)

    def _resetMiniMapLevel(self):
        """Snap the minimap back to the level the player is standing on."""
        if not self._isMiniMapVisible():
            self.status.set("Minimap is off")
            return
        self._setMiniMapViewZ(self.currentZ)

    # Half-width of the explored-rooms grid drawn in the text-mode minimap; the
    # grid is (2 * radius + 1) rooms on a side, centered on the current room.
    _TEXT_MINIMAP_RADIUS = 2

    def _buildTextMinimapRows(self):
        """Build the ASCII rows of the text-mode minimap: a square window of
        rooms centered on the current room. The current room shows the facing
        arrow, other rooms known this session show ``#``, and unknown rooms
        show ``.``. North is up (smaller y at the top).

        While another level is being paged through, its known rooms are shown
        instead and the center cell becomes ``+`` — the player is not on that
        level, so the marker means "directly above or below you" rather than
        "you are here"."""
        currentX = self.currentRoom.getX()
        currentY = self.currentRoom.getY()
        displayZ = self.getMiniMapDisplayZ()
        # Restricted to the displayed level so exploring a cave never marks the
        # surface room directly above it as explored.
        knownRooms = {
            (room.getX(), room.getY())
            for room in self.map.getRooms()
            if room.getZ() == displayZ
        }
        if displayZ == self.currentZ:
            dirArrows = {0: "^", 1: "<", 2: "v", 3: ">"}
            center = dirArrows.get(self.player.getDirection(), "@")
        else:
            center = "+"
        radius = self._TEXT_MINIMAP_RADIUS
        rows = []
        for y in range(currentY - radius, currentY + radius + 1):
            cells = []
            for x in range(currentX - radius, currentX + radius + 1):
                if x == currentX and y == currentY:
                    cells.append(center)
                elif (x, y) in knownRooms:
                    cells.append("#")
                else:
                    cells.append(".")
            rows.append("".join(cells))
        return rows

    def _drawTextMinimap(self):
        drawX, drawY = self._getMiniMapPanelOrigin()
        roomX = self.currentRoom.getX()
        roomY = self.currentRoom.getY() * -1
        dirArrows = {0: "^", 1: "<", 2: "v", 3: ">"}
        facing = dirArrows.get(self.player.getDirection(), ".")
        label = f"[{roomX},{roomY}] {facing}"
        if self.config.dayNightCycleEnabled:
            phase = self.dayNightCycle.getPhase(self.tickCounter.getTick())
            label += f" {phase}"
        rows = self._buildTextMinimapRows()
        # A paged-to level is not where the player is standing, so say so rather
        # than letting an unfamiliar room grid look like their own surroundings.
        viewLabel = self._buildMiniMapViewLabel()
        lines = [label] if viewLabel is None else [label, viewLabel]
        lineHeight = 14
        width = max(96, max(len(line) for line in lines) * 8, len(rows[0]) * 8)
        height = 20 + (len(lines) - 1) * lineHeight + len(rows) * lineHeight
        self.renderer.drawRectangle(drawX, drawY, width, height, palette.NEAR_BLACK)
        for index, line in enumerate(lines):
            self.renderer.drawTextLeftAligned(
                line, drawX, drawY + 10 + index * lineHeight, 12, palette.MEDIUM_GRAY
            )
        rowsTop = drawY + 24 + (len(lines) - 1) * lineHeight
        for index, row in enumerate(rows):
            self.renderer.drawTextLeftAligned(
                row, drawX, rowsTop + index * lineHeight, 12, palette.MEDIUM_GRAY
            )

    def drawMiniMap(self):
        if not self.renderer.supportsImageLoading():
            self._drawTextMinimap()
            return
        displayZ = self.getMiniMapDisplayZ()
        # Each level has its own stitched map, so a change of the displayed level
        # must drop the cached surface -- otherwise the previous level's image
        # keeps being drawn after descending, ascending or paging.
        if self._miniMapCachedZ != displayZ:
            self._cachedMiniMapImage = None
            self._miniMapLoadFailed = False
            self._miniMapCachedZ = displayZ
        mapImagePath = self.mapImageUpdater.getMapImagePath(displayZ)
        if not os.path.isfile(mapImagePath):
            if self._cachedMiniMapImage is not None:
                mapImage = self._cachedMiniMapImage
            else:
                # On the player's own level a missing map simply draws nothing
                # (it appears as soon as the first capture is stitched), but a
                # level paged to deliberately needs to say why it is blank.
                if displayZ != self.currentZ:
                    self._drawMiniMapUnexploredPanel()
                return
        else:
            # only reload from disk every 60 ticks to avoid I/O every frame
            currentTick = self.tickCounter.getTick()
            if (
                self._cachedMiniMapImage is None
                or currentTick - self._miniMapLastLoadTick >= 60
            ):
                loaded = self.renderer.tryLoadImage(mapImagePath)
                if loaded is not None:
                    mapImage = loaded
                    self._cachedMiniMapImage = mapImage
                    self._miniMapLastLoadTick = currentTick
                    self._miniMapLoadFailed = False
                else:
                    # Log once on the good->failed transition so a persistently
                    # missing/corrupt mapImage.png is diagnosable, without
                    # spamming a log line on every 60-tick reload attempt.
                    if not self._miniMapLoadFailed:
                        _logger.warning(
                            "could not load minimap image; "
                            "keeping last good frame if available",
                            path=mapImagePath,
                        )
                        self._miniMapLoadFailed = True
                    if self._cachedMiniMapImage is not None:
                        mapImage = self._cachedMiniMapImage
                    else:
                        return
            else:
                mapImage = self._cachedMiniMapImage

        gameArea = self.renderer.getGameAreaRect()
        minimapSize = gameArea.width * self.minimapScaleFactor
        mapImage = self.renderer.scaleImage(
            mapImage,
            (
                minimapSize,
                minimapSize,
            ),
        )

        drawX, drawY = self._getMiniMapPanelOrigin()

        backgroundColor = palette.GRAY
        # mapImage was scaled to (minimapSize, minimapSize) above, so its drawn
        # footprint is minimapSize on each side (avoids reading surface metrics).
        self.renderer.drawRectangle(
            drawX,
            drawY,
            minimapSize + 20,
            minimapSize + 20,
            backgroundColor,
        )

        # blit in top left corner with 10px padding
        self.renderer.drawImage(mapImage, (drawX + 10, drawY + 10))

        self._drawMiniMapViewCaption(drawX, drawY + minimapSize + 20)

    def _getMiniMapPanelOrigin(self):
        """Top-left corner of the drawn minimap panel, drag offset included."""
        minimapOx, minimapOy = self.hudDragManager.getOffset("minimap")
        return self.minimapX + minimapOx, self.minimapY + minimapOy

    def _drawMiniMapViewCaption(self, drawX, drawY):
        """Draw the "not your level" caption under the graphical minimap. Does
        nothing while the minimap shows the player's own level."""
        caption = self._buildMiniMapViewLabel()
        if caption is None:
            return
        fontSize = 14
        self.renderer.drawRectangle(
            drawX, drawY, len(caption) * 8 + 12, fontSize + 10, palette.NEAR_BLACK
        )
        self.renderer.drawTextLeftAligned(
            caption, drawX + 6, drawY + 5, fontSize, (200, 160, 50)
        )

    def _drawMiniMapUnexploredPanel(self):
        """Stand in for the minimap when the level being paged through has no
        stitched map yet, so the paging keys never look like they did nothing."""
        gameArea = self.renderer.getGameAreaRect()
        minimapSize = gameArea.width * self.minimapScaleFactor
        drawX, drawY = self._getMiniMapPanelOrigin()
        self.renderer.drawRectangle(
            drawX, drawY, minimapSize + 20, minimapSize + 20, palette.NEAR_BLACK
        )
        label = f"{self._describeLevel(self.getMiniMapDisplayZ()).capitalize()} — unexplored"
        self.renderer.drawTextLeftAligned(
            label, drawX + 10, drawY + 10, 14, palette.MEDIUM_GRAY
        )
        self._drawMiniMapViewCaption(drawX, drawY + minimapSize + 20)

    def _iterateVisibleRoomOffsets(self, gameArea):
        """Yield (roomX, roomY, roomOffsetX, roomOffsetY) for visible rooms."""
        playerLocation = self.getLocationOfPlayer()
        playerGridX = playerLocation.getX()
        playerGridY = playerLocation.getY()
        gridSize = self.config.gridSize
        roomPixelWidth = gridSize * self.locationWidth
        roomPixelHeight = gridSize * self.locationHeight
        centerX = gameArea.x + gameArea.width / 2
        centerY = gameArea.y + gameArea.height / 2
        playerPixelX = playerGridX * self.locationWidth + self.locationWidth / 2
        playerPixelY = playerGridY * self.locationHeight + self.locationHeight / 2
        baseOffsetX = centerX - playerPixelX
        baseOffsetY = centerY - playerPixelY
        currentRoomX = self.currentRoom.getX()
        currentRoomY = self.currentRoom.getY()
        halfWidth = gameArea.width / 2
        halfHeight = gameArea.height / 2
        roomsH = int(halfWidth / roomPixelWidth) + 1
        roomsV = int(halfHeight / roomPixelHeight) + 1
        for dx in range(-roomsH, roomsH + 1):
            for dy in range(-roomsV, roomsV + 1):
                roomX = currentRoomX + dx
                roomY = currentRoomY + dy
                if self.config.worldBorder != 0 and (
                    abs(roomX) > self.config.worldBorder
                    or abs(roomY) > self.config.worldBorder
                ):
                    continue
                roomOffsetX = baseOffsetX + dx * roomPixelWidth
                roomOffsetY = baseOffsetY + dy * roomPixelHeight
                if (
                    roomOffsetX + roomPixelWidth < gameArea.x
                    or roomOffsetX > gameArea.right
                    or roomOffsetY + roomPixelHeight < gameArea.y
                    or roomOffsetY > gameArea.bottom
                ):
                    continue
                yield roomX, roomY, roomOffsetX, roomOffsetY

    def _collectLightSourcesFromRoom(self, room, offsetX, offsetY, sources):
        # The tile-coordinate collector is shared with WorldViewBuilder; the 2D
        # overlay converts each light to the screen pixel at its tile centre.
        locWidth = self.locationWidth
        locHeight = self.locationHeight
        halfW = locWidth / 2
        halfH = locHeight / 2
        for tileX, tileY, radiusTiles, _ in collectLightSources(room):
            sources.append(
                (
                    offsetX + tileX * locWidth + halfW,
                    offsetY + tileY * locHeight + halfH,
                    radiusTiles,
                )
            )

    def _publishWorldView(self):
        # One boolean check per sink per tick; the builder runs only when some
        # sink wants a view, so 2D frontends never pay for it.
        wanting = [sink for sink in self.worldViewSinks if sink.wantsWorldView()]
        if not wanting:
            return
        worldView = self.worldViewBuilder.build(
            self.map,
            self.player,
            self.tickCounter.getTick(),
            max(sink.getWantedRadiusRooms() for sink in wanting),
        )
        if worldView is None:
            return
        for sink in wanting:
            sink.publish(worldView)

    def drawFollowMode(self):
        gameArea = self.renderer.getGameAreaRect()
        collectLights = self.config.dayNightCycleEnabled
        if collectLights:
            self._frameLightSources = []

        for roomX, roomY, roomOffsetX, roomOffsetY in self._iterateVisibleRoomOffsets(
            gameArea
        ):
            room = self.getOrLoadRoom(roomX, roomY)
            room.drawWithOffset(
                self.locationWidth,
                self.locationHeight,
                roomOffsetX,
                roomOffsetY,
                gameArea.right,
                gameArea.bottom,
            )
            if collectLights:
                self._collectLightSourcesFromRoom(
                    room, roomOffsetX, roomOffsetY, self._frameLightSources
                )

    def _prepareWorldForView(self, gameArea):
        # RFC 0017 stage 3: a frontend that draws the world from the published
        # WorldView (drawsWorldFromView) owns the tiles and the day/night look,
        # so only a transparent hole is cut for it. The rooms the 2D view
        # would have drawn are still loaded through the same getOrLoadRoom
        # calls, so which rooms exist (and are later saved) does not depend on
        # the view mode.
        if self.config.cameraFollowPlayer:
            for roomX, roomY, _, _ in self._iterateVisibleRoomOffsets(gameArea):
                self.getOrLoadRoom(roomX, roomY)
        self.renderer.clearRegion(gameArea)

    def _drawPausedOverlay(self):
        width, height = self.renderer.getDisplaySize()
        self.renderer.drawTranslucentOverlay((0, 0, 0, 140))
        self.renderer.drawText(
            "PAUSED", width / 2, height / 2 - 20, 56, palette.LIGHT_GRAY
        )
        resumeHint = (
            "Press any key to resume"
            if not self.renderer.supportsImageLoading()
            else "Click the window or press any key to resume"
        )
        self.renderer.drawText(
            resumeHint, width / 2, height / 2 + 28, 22, palette.MEDIUM_GRAY
        )

    def _drawDayNightPhaseIndicator(self):
        phase = self.dayNightCycle.getPhase(self.tickCounter.getTick())
        label = phase.capitalize()
        phaseColors = {
            "day": (255, 220, 90),
            "dusk": (240, 140, 90),
            "night": (140, 160, 255),
            "dawn": (255, 180, 140),
        }
        color = phaseColors.get(phase, palette.LIGHT_GRAY)
        self.renderer.drawText(label, 30, 20, 18, color)

    def _drawDeathOverlay(self):
        width, height = self.renderer.getDisplaySize()
        self.renderer.drawTranslucentOverlay((0, 0, 0, 160))
        self.renderer.drawText(
            "YOU DIED", width / 2, height / 2 - 30, 64, (220, 60, 60)
        )
        secondsLeft = max(
            1,
            int(
                (self.deathRespawnTicksRemaining + self.config.ticksPerSecond - 1)
                / self.config.ticksPerSecond
            ),
        )
        self.renderer.drawText(
            f"Respawning in {secondsLeft}...",
            width / 2,
            height / 2 + 30,
            28,
            palette.LIGHT_GRAY,
        )

    def drawHelpOverlay(self):
        x, y = self.renderer.getDisplaySize()
        overlayWidth = x * 0.6
        overlayHeight = y * 0.75
        overlayX = x / 2 - overlayWidth / 2
        overlayY = y / 2 - overlayHeight / 2

        self.renderer.drawRectangle(
            overlayX, overlayY, overlayWidth, overlayHeight, palette.NEAR_BLACK
        )

        kb = self.keyBindings

        titleY = overlayY + 25
        isTextMode = not self.renderer.supportsImageLoading()
        closeHelpAction = "alt_toggle_help" if isTextMode else "toggle_help"
        closeKeyName = kb.getKeyName(closeHelpAction).upper()
        self.renderer.drawText(
            f"Controls  ({closeKeyName} to close)",
            x / 2,
            titleY,
            28,
            palette.WHITE,
        )

        def keyName(action):
            return kb.getKeyName(action).upper()

        # Render sectioned help: None-entries are section headers, strings are items
        # Build sectioned structure from flat helpLines by inserting headers
        if isTextMode:
            sections = [
                (
                    "MOVEMENT",
                    [
                        "W/A/S/D or Arrows  -  Move",
                        f"{keyName('run_toggle')}  -  Run toggle",
                        f"{keyName('crouch_toggle')}  -  Crouch toggle",
                    ],
                ),
                (
                    "ACTIONS",
                    [
                        f"{keyName('gather')}  -  Gather / Pick up (facing tile)",
                        f"{keyName('place')}  -  Interact / Place (facing tile)",
                        f"{keyName('look')}  -  Examine facing tile",
                        "1-0  -  Select hotbar slot",
                        f"{keyName('hotbar_cycle_left')} {keyName('hotbar_cycle_right')}  -  Cycle hotbar",
                        f"{keyName('inventory')}  -  Inventory",
                        f"{keyName('codex')}  -  Codex",
                    ],
                ),
                (
                    "HUD",
                    [
                        f"{keyName('toggle_minimap')}  -  Toggle minimap",
                        f"{keyName('alt_minimap_level_up')}/{keyName('alt_minimap_level_down')}  -  Map of level above/below",
                        f"{keyName('alt_minimap_level_reset')}  -  Map back to your level",
                        f"{keyName('toggle_camera_follow')}  -  Toggle camera follow",
                        f"{keyName('alt_toggle_debug')}  -  Toggle debug info",
                        f"{keyName('alt_screenshot')}  -  Take screenshot (.txt)",
                    ],
                ),
                (
                    "SYSTEM",
                    [
                        "Esc  -  Open menu",
                        f"{keyName('alt_toggle_help')}  -  Toggle this help",
                    ],
                ),
            ]
        else:
            sections = [
                (
                    "MOVEMENT",
                    [
                        "W/A/S/D or Arrows  -  Move",
                        f"{keyName('run')}  -  Run (hold)  /  {keyName('run_toggle')}  -  Toggle",
                        f"{keyName('crouch')}  -  Crouch (hold)  /  {keyName('crouch_toggle')}  -  Toggle",
                    ],
                ),
                (
                    "ACTIONS",
                    [
                        f"Left Click / {keyName('gather')}  -  Gather / Pick up (facing tile)",
                        f"Right Click / {keyName('place')}  -  Interact / Place (facing tile)",
                        f"Middle Click  -  Drag HUD elements",
                        f"{keyName('look')}  -  Examine facing tile",
                        "1-0 / Scroll  -  Select hotbar slot",
                        f"{keyName('hotbar_cycle_left')} {keyName('hotbar_cycle_right')}  -  Cycle hotbar",
                        f"{keyName('inventory')}  -  Inventory",
                        f"{keyName('codex')}  -  Codex",
                    ],
                ),
                (
                    "HUD",
                    [
                        f"{keyName('toggle_minimap')}  -  Toggle minimap",
                        f"{keyName('minimap_zoom_in')}/{keyName('minimap_zoom_out')}  -  Resize minimap",
                        f"{keyName('minimap_level_up')}/{keyName('minimap_level_down')}  -  Map of level above/below",
                        f"{keyName('minimap_level_reset')}  -  Map back to your level",
                        f"{keyName('toggle_camera_follow')}  -  Toggle camera follow",
                        f"{keyName('toggle_debug')}  -  Toggle debug info",
                        f"{keyName('screenshot')}  -  Take screenshot",
                    ],
                ),
                (
                    "SYSTEM",
                    [
                        "Esc  -  Open menu",
                        f"{keyName('toggle_help')}  -  Toggle this help",
                    ],
                ),
            ]

        lineY = titleY + 40
        lineSpacing = 22
        headerSpacing = 30
        indent = "  "
        for sectionTitle, items in sections:
            self.renderer.drawText(sectionTitle, x / 2, lineY, 18, palette.WHITE)
            lineY += headerSpacing
            for line in items:
                self.renderer.drawText(
                    indent + line, x / 2, lineY, 18, palette.LIGHT_GRAY
                )
                lineY += lineSpacing
            lineY += 6

    def _getHotbarDefaultRect(self):
        """Return the default bounding rect for the hotbar (no drag offset)."""
        displayWidth = self.renderer.getDisplayWidth()
        displayHeight = self.renderer.getDisplayHeight()
        itemPreviewXPos = displayWidth / 2 - HOTBAR_SLOT_SIZE * 5 - HOTBAR_SLOT_SIZE / 2
        itemPreviewYPos = displayHeight - HOTBAR_BOTTOM_OFFSET
        barXPos = itemPreviewXPos - HOTBAR_PADDING
        barYPos = itemPreviewYPos - HOTBAR_PADDING
        barWidth = HOTBAR_SLOT_SIZE * 11 + HOTBAR_PADDING
        barHeight = HOTBAR_SLOT_SIZE + HOTBAR_PADDING * 2
        return Rect(barXPos, barYPos, barWidth, barHeight)

    def _getMinimapDefaultRect(self):
        """Return the default bounding rect for the minimap (no drag offset)."""
        gameArea = self.renderer.getGameAreaRect()
        minimapSize = gameArea.width * self.minimapScaleFactor
        return Rect(
            self.minimapX,
            self.minimapY,
            minimapSize + 20,
            minimapSize + 20,
        )

    def _drawDayNightOverlay(self, gameArea):
        opacity = self.dayNightCycle.getOverlayOpacity(self.tickCounter.getTick())
        if opacity <= 0:
            return
        # Game logic decides how dark it is and where the lights are; the
        # Renderer owns the per-pixel dimming + light-mask compositing (so a
        # text/null backend simply skips it — epic #433 / #463).
        lightSources = [
            (screenX, screenY, int(radiusTiles * self.locationWidth))
            for screenX, screenY, radiusTiles in self._frameLightSources
        ]
        self.renderer.drawDayNightOverlay(
            (gameArea.x, gameArea.y, gameArea.width, gameArea.height),
            opacity,
            lightSources,
        )

    def _drawHotbarSelectionIndicator(self, xPos, yPos, slotWidth, slotHeight):
        self.renderer.drawSelectionHighlight(
            xPos, yPos, slotWidth, slotHeight, (255, 255, 0)
        )

    def _drawHotbar(self):
        hotbarOx, hotbarOy = self.hudDragManager.getOffset("hotbar")
        slotStartX = (
            self.renderer.getDisplayWidth() / 2
            - HOTBAR_SLOT_SIZE * 5
            - HOTBAR_SLOT_SIZE / 2
        ) + hotbarOx
        slotY = self.renderer.getDisplayHeight() - HOTBAR_BOTTOM_OFFSET + hotbarOy

        barXPos = slotStartX - HOTBAR_PADDING
        barYPos = slotY - HOTBAR_PADDING
        barWidth = HOTBAR_SLOT_SIZE * 11 + HOTBAR_PADDING
        barHeight = HOTBAR_SLOT_SIZE + HOTBAR_PADDING * 2
        self.renderer.drawRectangle(
            barXPos, barYPos, barWidth, barHeight, palette.BLACK
        )

        isTextMode = not self.renderer.supportsImageLoading()
        selectedIndex = self.player.getInventory().getSelectedInventorySlotIndex()
        firstTenInventorySlots = self.player.getInventory().getFirstTenInventorySlots()
        # On narrow terminals slotStartX can be negative, pushing slot 1 off the
        # left edge.  In text mode clamp to 0 so the first slot is always visible.
        slotX = max(0.0, slotStartX) if isTextMode else slotStartX
        for i, inventorySlot in enumerate(firstTenInventorySlots):
            if inventorySlot.isEmpty():
                self.renderer.drawRectangle(
                    slotX, slotY, HOTBAR_SLOT_SIZE, HOTBAR_SLOT_SIZE, palette.WHITE
                )
                if isTextMode:
                    self.renderer.drawImage("-", (slotX, slotY))
            else:
                item = inventorySlot.getContents()[0]
                scaledImage = self.renderer.scaleImage(
                    self.renderer.loadImage(item.getImagePath()),
                    (HOTBAR_SLOT_SIZE, HOTBAR_SLOT_SIZE),
                )
                self.renderer.drawImage(scaledImage, (slotX, slotY))
                self.renderer.drawText(
                    str(inventorySlot.getNumItems()),
                    slotX + HOTBAR_SLOT_SIZE - 20,
                    slotY + HOTBAR_SLOT_SIZE - 20,
                    20,
                    palette.WHITE,
                )

            if i == selectedIndex:
                self._drawHotbarSelectionIndicator(
                    slotX, slotY, HOTBAR_SLOT_SIZE, HOTBAR_SLOT_SIZE
                )

            label = str(i + 1) if i < 9 else "0"
            if isTextMode:
                self.renderer.drawTextLeftAligned(
                    label, slotX, slotY - HOTBAR_SLOT_SIZE // 2, 12, palette.MEDIUM_GRAY
                )
            else:
                self.renderer.drawText(
                    label,
                    slotX + HOTBAR_SLOT_SIZE / 2,
                    slotY + HOTBAR_SLOT_SIZE + 8,
                    12,
                    (120, 120, 120),
                )

            slotX += HOTBAR_SLOT_SIZE + HOTBAR_SLOT_GAP

        if isTextMode:
            selectedSlot = self.player.getInventory().getSelectedInventorySlot()
            if not selectedSlot.isEmpty():
                item = selectedSlot.getContents()[0]
                count = selectedSlot.getNumItems()
                itemLabel = (
                    f"{item.getName()} x{count}" if count > 1 else item.getName()
                )
            else:
                itemLabel = "-"
            self.renderer.drawText(
                itemLabel,
                self.renderer.getDisplayWidth() / 2,
                slotY + HOTBAR_SLOT_SIZE + 16,
                14,
                palette.LIGHT_GRAY,
            )

    def _drawDepthIndicator(self):
        depth = abs(self.currentZ)
        isTextMode = not self.renderer.supportsImageLoading()
        if isTextMode:
            label = f"[Cave Lvl {depth}]"
            self.renderer.drawText(
                label, self.renderer.getDisplayWidth() - 10, 1, 12, (200, 160, 50)
            )
            return
        label = f"Cave — Level {depth}"
        fontSize = 18
        displayWidth = self.renderer.getDisplayWidth()
        x = int(displayWidth * 0.85)
        y = 60
        # draw a dark pill behind the text for legibility
        pillW = len(label) * 10 + 16
        pillH = fontSize + 12
        self.renderer.drawRectangle(
            x - pillW // 2, y - pillH // 2, pillW, pillH, (20, 20, 20)
        )
        self.renderer.drawText(label, x, y, fontSize, (200, 160, 50))

    def _drawDebugInfo(self):
        displayWidth = self.renderer.getDisplayWidth()
        displayHeight = self.renderer.getDisplayHeight()
        tickValue = self.tickCounter.getTick()
        measuredTps = int(self.tickCounter.getMeasuredTicksPerSecond())
        peakTps = int(self.tickCounter.getHighestMeasuredTicksPerSecond())
        rightX = displayWidth - 100
        white = palette.WHITE

        self.renderer.drawText(
            "Tick: " + str(tickValue) + " (" + str(measuredTps) + " TPS)",
            rightX,
            20,
            20,
            white,
        )
        self.renderer.drawText("Peak TPS: " + str(peakTps), rightX, 40, 20, white)

        roomX = self.currentRoom.getX()
        roomY = self.currentRoom.getY() * -1
        coordinatesText = "(" + str(roomX) + ", " + str(roomY) + ")"
        coordY = displayHeight - 40 if self.config.showMiniMap else 20
        self.renderer.drawText(coordinatesText, 30, coordY, 20, white)

        if self.config.dayNightCycleEnabled:
            cyclePhase = self.dayNightCycle.getPhase(tickValue)
            cycleOpacity = self.dayNightCycle.getOverlayOpacity(tickValue)
            self.renderer.drawText(
                "Cycle: " + cyclePhase + " (" + str(cycleOpacity) + ")",
                rightX,
                60,
                20,
                white,
            )

    def draw(self):
        gameArea = self.renderer.getGameAreaRect()

        if (
            self.config.showMiniMap
            and self.renderer.supportsImageLoading()
            and not self.isCurrentRoomSavedAsPNG()
        ):
            self.saveCurrentRoomAsPNG()

        self.renderer.clearScreen(palette.BLACK)

        if self.renderer.drawsWorldFromView():
            self._prepareWorldForView(gameArea)
        else:
            self.renderer.setClipRegion(gameArea)
            self.renderer.clearScreen(self.currentRoom.getBackgroundColor())

            if self.config.cameraFollowPlayer:
                self.drawFollowMode()
            else:
                self.currentRoom.drawWithOffset(
                    self.locationWidth, self.locationHeight, gameArea.x, gameArea.y
                )
                if self.config.dayNightCycleEnabled:
                    self._frameLightSources = []
                    self._collectLightSourcesFromRoom(
                        self.currentRoom,
                        gameArea.x,
                        gameArea.y,
                        self._frameLightSources,
                    )

            if self.config.dayNightCycleEnabled:
                self._drawDayNightOverlay(gameArea)

            self.renderer.setClipRegion(None)

        statusOx, statusOy = self.hudDragManager.getOffset("status")
        self.status.draw(statusOx, statusOy)
        energyOx, energyOy = self.hudDragManager.getOffset("energyBar")
        self.energyBar.draw(energyOx, energyOy)

        self._drawHotbar()

        if self.currentZ < 0:
            self._drawDepthIndicator()

        if self.config.dayNightCycleEnabled and self.renderer.supportsImageLoading():
            self._drawDayNightPhaseIndicator()

        if self.config.debug:
            self._drawDebugInfo()

        if self.config.showMiniMap and self.minimapScaleFactor > 0:
            self.drawMiniMap()
        elif not self.renderer.supportsImageLoading():
            self._drawTextMinimap()

        if not self.showHelp:
            helpAction = (
                "alt_toggle_help"
                if not self.renderer.supportsImageLoading()
                else "toggle_help"
            )
            helpKeyName = self.keyBindings.getKeyName(helpAction).upper()
            hintLabel = f"{helpKeyName}: Help"
            hintX = self.renderer.getDisplayWidth() - 50
            hintY = self.renderer.getDisplayHeight() - 20
            self.renderer.drawText(hintLabel, hintX, hintY, 16, palette.MEDIUM_GRAY)

            if not self.renderer.supportsImageLoading():
                kb = self.keyBindings
                gatherKey = kb.getKeyName("gather").upper()
                placeKey = kb.getKeyName("place").upper()
                actionHint = f"{gatherKey}: Gather  {placeKey}: Interact"
                self.renderer.drawTextLeftAligned(
                    actionHint, 0, hintY, 16, palette.MEDIUM_GRAY
                )

        self.drawCursorSlot()

        if self.deathRespawnTicksRemaining > 0:
            self._drawDeathOverlay()

        if self.pausedByFocusLoss:
            self._drawPausedOverlay()

        if self.showHelp:
            self.drawHelpOverlay()

        self.renderer.present()

    def getHotbarSlotAtMousePosition(self):
        x, y = self.inputSource.getMousePosition()
        displayWidth = self.renderer.getDisplayWidth()
        displayHeight = self.renderer.getDisplayHeight()
        hotbarOx, hotbarOy = self.hudDragManager.getOffset("hotbar")
        itemPreviewXPos = (
            displayWidth / 2 - HOTBAR_SLOT_SIZE * 5 - HOTBAR_SLOT_SIZE / 2 + hotbarOx
        )
        itemPreviewYPos = displayHeight - HOTBAR_BOTTOM_OFFSET + hotbarOy
        itemPreviewWidth = HOTBAR_SLOT_SIZE
        itemPreviewHeight = HOTBAR_SLOT_SIZE
        for i in range(10):
            slotX = itemPreviewXPos + i * (itemPreviewWidth + HOTBAR_SLOT_GAP)
            if (
                x >= slotX
                and x < slotX + itemPreviewWidth
                and y >= itemPreviewYPos
                and y < itemPreviewYPos + itemPreviewHeight
            ):
                return i
        return -1

    def returnCursorSlotToInventory(self):
        if self.cursorSlot.isEmpty():
            return

        remainingItems = []
        for item in self.cursorSlot.getContents():
            if not self.player.getInventory().placeIntoFirstAvailableInventorySlot(
                item
            ):
                remainingItems.append(item)

        self.cursorSlot.setContents(remainingItems)
        if len(remainingItems) > 0:
            self.status.set("Inventory full", duration=150)

    def drawCursorSlot(self):
        if self.cursorSlot.isEmpty():
            return
        item = self.cursorSlot.getContents()[0]
        image = self.renderer.loadImage(item.getImagePath())
        scaledImage = self.renderer.scaleImage(image, (50, 50))
        self.renderer.drawImage(scaledImage, self.inputSource.getMousePosition())
        numItems = self.cursorSlot.getNumItems()
        if numItems > 1:
            mouseX, mouseY = self.inputSource.getMousePosition()
            self.renderer.drawText(
                str(numItems),
                mouseX + 30,
                mouseY + 30,
                20,
                palette.WHITE,
            )

    def _handleHotbarClick(self, hotbarIndex):
        inventory = self.player.getInventory()
        hotbarSlot = inventory.getInventorySlots()[hotbarIndex]
        if self.inputSource.getMouseButtons()[2]:  # right click
            if not self.cursorSlot.isEmpty():
                # place cursor item into clicked hotbar slot
                if hotbarSlot.isEmpty():
                    hotbarSlot.setContents(self.cursorSlot.getContents())
                    self.cursorSlot.setContents([])
                elif (
                    self.cursorSlot.getContents()[0].getName()
                    == hotbarSlot.getContents()[0].getName()
                ):
                    inventory.mergeIntoSlot(self.cursorSlot, hotbarSlot)
                else:
                    temp = hotbarSlot.getContents()
                    hotbarSlot.setContents(self.cursorSlot.getContents())
                    self.cursorSlot.setContents(temp)
            elif not hotbarSlot.isEmpty():
                # move hotbar item to first available non-hotbar inventory slot
                items = list(hotbarSlot.getContents())
                hotbarSlot.setContents([])
                remaining = []
                for item in items:
                    if not inventory.placeIntoFirstAvailableNonHotbarSlot(item):
                        remaining.append(item)
                if len(remaining) > 0:
                    hotbarSlot.setContents(remaining)
                    self.status.set("Inventory full", duration=150)
                else:
                    self.status.set("Moved to inventory")
        elif self.inputSource.getMouseButtons()[0]:  # left click
            if self.cursorSlot.isEmpty():
                if not hotbarSlot.isEmpty():
                    self.cursorSlot.setContents(hotbarSlot.getContents())
                    hotbarSlot.setContents([])
            elif (
                not hotbarSlot.isEmpty()
                and self.cursorSlot.getContents()[0].getName()
                == hotbarSlot.getContents()[0].getName()
            ):
                inventory.mergeIntoSlot(self.cursorSlot, hotbarSlot)
            else:
                temp = hotbarSlot.getContents()
                hotbarSlot.setContents(self.cursorSlot.getContents())
                self.cursorSlot.setContents(temp)

    def _handleWorldClick(self):
        if self.inputSource.getMouseButtons()[0]:  # left click
            self.player.setGathering(True)
        elif self.inputSource.getMouseButtons()[2]:  # right click
            self.player.setPlacing(True)

    def handleMouseDownEvent(self, event):
        # Middle-click initiates HUD drag
        if event.button == MIDDLE_MOUSE_BUTTON:
            mx, my = self.inputSource.getMousePosition()
            self.hudDragManager.handleMouseDown(mx, my)
            return

        if self.showInventory:
            invKey = self.keyBindings.getKeyName("inventory").upper()
            self.status.set(f"Close inventory first ({invKey})")
            return

        hotbarIndex = self.getHotbarSlotAtMousePosition()
        if hotbarIndex != -1:
            self._handleHotbarClick(hotbarIndex)
            return

        if not self.cursorSlot.isEmpty():
            # clicking outside hotbar with cursor item returns it to inventory
            self.returnCursorSlotToInventory()
            return

        self._handleWorldClick()

    def handleMouseUpEvent(self, event):
        # Finish HUD drag on middle-button release
        if event.button == MIDDLE_MOUSE_BUTTON and self.hudDragManager.isDragging():
            mx, my = self.inputSource.getMousePosition()
            sw = self.renderer.getDisplayWidth()
            sh = self.renderer.getDisplayHeight()
            self.hudDragManager.handleMouseUp(mx, my, sw, sh)
            return
        if not self.inputSource.getMouseButtons()[0]:
            self.player.setGathering(False)
        if not self.inputSource.getMouseButtons()[2]:
            self.player.setPlacing(False)

    def handleMouseMotionEvent(self):
        if self.hudDragManager.isDragging():
            mx, my = self.inputSource.getMousePosition()
            sw = self.renderer.getDisplayWidth()
            sh = self.renderer.getDisplayHeight()
            self.hudDragManager.handleMouseMotion(mx, my, sw, sh)

    def handleMouseWheelEvent(self, event):
        if event.scrollY != 0:
            current = self.player.getInventory().getSelectedInventorySlotIndex()
            delta = -1 if event.scrollY > 0 else 1
            # Route through changeSelectedInventorySlot so a wheel-cycle announces
            # the newly selected slot the same way the number keys do.
            self.changeSelectedInventorySlot((current + delta) % 10)

    def handleMouseOver(self):
        location = self.getLocationAtMousePosition()
        if location == -1:
            # mouse is not over a location
            return
        livingDescribed = False
        fallbackName = None
        for entityId in location.getEntities():
            entity = location.getEntity(entityId)
            if isinstance(entity, LivingEntity):
                statusString = entity.getName()
                if isinstance(entity, Npc):
                    state, goal = self.npcManager.getBehaviorInfo(entity)
                    statusString += f" [{self.npcManager.getModeDisplay()}:{state}]"
                    if goal:
                        statusString += f" — {goal}"
                elif self.config.debug:
                    # include energy and age
                    statusString += (
                        " (energy="
                        + str(entity.getEnergy())
                        + "/"
                        + str(entity.getTargetEnergy())
                        + ", age="
                        + str(entity.getAge(self.tickCounter.getTick()))
                        + ")"
                    )
                self.status.set(statusString)
                livingDescribed = True
                break
            if fallbackName is None and hasattr(entity, "getName"):
                if isinstance(entity, Chest):
                    if entity.getStoredInventory().getNumItems() > 0:
                        fallbackName = entity.getName() + " (contains items)"
                    else:
                        fallbackName = entity.getName() + " (empty)"
                else:
                    fallbackName = entity.getName()
        if not livingDescribed and fallbackName is not None:
            self.status.set(fallbackName)

    def savePlayerLocationToFile(self):
        self.persistence.savePlayerLocationToFile(self.currentRoom, self.currentZ)

    def loadPlayerLocationFromFile(self):
        result, z = self.persistence.loadPlayerLocationFromFile(self.map)
        if result is not None:
            self.currentRoom = result
            self.currentZ = z

    def savePlayerAttributesToFile(self):
        self.persistence.savePlayerAttributesToFile()

    def loadPlayerAttributesFromFile(self):
        self.persistence.loadPlayerAttributesFromFile()

    def savePlayerInventoryToFile(self):
        inventoryJsonReaderWriter = InventoryJsonReaderWriter(self.config)
        if not self.persistence.savePlayerInventoryToFile(inventoryJsonReaderWriter):
            self.status.set("Could not save inventory (invalid data)")

    def loadPlayerInventoryFromFile(self):
        inventoryJsonReaderWriter = InventoryJsonReaderWriter(self.config)
        self.persistence.loadPlayerInventoryFromFile(inventoryJsonReaderWriter)

    def saveCodexToFile(self):
        codexReaderWriter = CodexJsonReaderWriter(self.config)
        if not codexReaderWriter.save(self.codex.getDiscoveredEntities()):
            self.status.set("Could not save codex (invalid data)")

    def loadCodexFromFile(self):
        codexReaderWriter = CodexJsonReaderWriter(self.config)
        entities = codexReaderWriter.load()
        if entities is not None:
            self.codex.setDiscovered(entities)

    def discoverEntitiesInRoom(self):
        seen = set()
        for entity in self.currentRoom.getLivingEntities().values():
            seen.add(entity.__class__.__name__)
        for locationId in self.currentRoom.getGrid().getLocations():
            location = self.currentRoom.getGrid().getLocation(locationId)
            for entityId in list(location.getEntities().keys()):
                entity = location.getEntity(entityId)
                seen.add(entity.__class__.__name__)
        for className in seen:
            if self.codex.discover(className):
                displayName = ENTITY_DISPLAY_NAMES.get(className, className)
                self.status.set("New codex entry: " + displayName)
                self.saveCodexToFile()

    def getNewLocationCoordinatesForLivingEntityBasedOnLocation(self, currentLocation):
        currentLocationX = currentLocation.getX()
        currentLocationY = currentLocation.getY()
        gridEdge = self.currentRoom.getGrid().getRows() - 1

        # Living entities have no facing direction, so corners resolve by
        # falling through to the X-axis branches below, i.e. horizontal
        # migration is preferred over vertical when both axes are at an edge.
        if currentLocationX == 0:
            return gridEdge, currentLocationY
        elif currentLocationX == gridEdge:
            return 0, currentLocationY
        elif currentLocationY == 0:
            return currentLocationX, gridEdge
        elif currentLocationY == gridEdge:
            return currentLocationX, 0
        else:
            raise Exception("Living entity is not on the edge of the room")

    def checkForLivingEntityDeaths(self):
        toRemove = []
        for livingEntityId in self.currentRoom.getLivingEntities():
            livingEntity = self.currentRoom.getEntity(livingEntityId)
            if livingEntity is None:
                _logger.debug(
                    "living entity not found in room",
                    entityId=str(livingEntityId),
                    roomName=self.currentRoom.getName(),
                )
                toRemove.append(livingEntityId)
                continue
            if livingEntity.isDead():
                toRemove.append(livingEntityId)

        for livingEntityId in toRemove:
            livingEntity = self.currentRoom.getEntity(livingEntityId)
            if livingEntity is None:
                self.currentRoom.removeLivingEntityById(livingEntityId)
                continue

            # drop NPC inventory before removing it
            if isinstance(livingEntity, Npc):
                self.npcManager.dropInventoryAtDeath(livingEntity, self.currentRoom)

            # spawn meat at the living entity's location before removing it
            locationId = livingEntity.getLocationID()
            if str(locationId) != "-1" and not isinstance(livingEntity, Npc):
                try:
                    location = self.currentRoom.getGrid().getLocation(locationId)
                    if isinstance(livingEntity, Chicken):
                        meat = ChickenMeat()
                        self.currentRoom.addEntityToLocation(meat, location)
                    elif isinstance(livingEntity, Bear):
                        meat = BearMeat()
                        self.currentRoom.addEntityToLocation(meat, location)
                except KeyError as ex:
                    _logger.debug(
                        "could not spawn meat for entity",
                        entityName=livingEntity.getName(),
                        locationId=str(locationId),
                        error=str(ex),
                    )

            self.currentRoom.removeEntity(livingEntity)
            self.currentRoom.removeLivingEntity(livingEntity)
            _logger.debug(
                "living entity died",
                entityName=livingEntity.getName(),
                roomName=self.currentRoom.getName(),
            )

        self.npcManager.cleanupDeadNpcs(self.currentRoom)
        if self.config.npcEnabled:
            self._cleanupDeadNpcsInRadius()

    def _cleanupDeadNpcsInRadius(self):
        """Remove dead NPCs from off-screen rooms in the simulation radius."""
        radius = self.config.npcSimulationRadius
        for dx in range(-radius, radius + 1):
            for dy in range(-radius, radius + 1):
                if dx == 0 and dy == 0:
                    continue
                room = self.map.getRoom(
                    self.currentRoom.getX() + dx,
                    self.currentRoom.getY() + dy,
                    self.currentZ,
                )
                if room == -1 or room is None:
                    continue
                for entityId in list(room.getLivingEntities().keys()):
                    entity = room.getLivingEntities().get(entityId)
                    if entity is None or not isinstance(entity, Npc):
                        continue
                    if entity.isDead():
                        self.npcManager.dropInventoryAtDeath(entity, room)
                        room.removeEntity(entity)
                        room.removeLivingEntity(entity)
                self.npcManager.cleanupDeadNpcs(room)

    def save(self):
        """Submit save operations to the background thread.
        Prepares room JSON snapshot on the main thread to avoid dict-iteration
        races, then writes files in the background.
        Skips if a save is already in progress to avoid stacking."""
        with self._saveLock:
            if self._saveInProgress:
                return
            self._saveInProgress = True
        # snapshot room JSON on the main thread (safe dict iteration)
        try:
            roomJson = self.roomJsonReaderWriter.generateJsonForRoom(self.currentRoom)
        except Exception as e:
            _logger.error("error preparing room snapshot for save", error=str(e))
            roomJson = None
        roomPath = self.config.getRoomFilePath(
            self.currentRoom.getX(), self.currentRoom.getY(), self.currentRoom.getZ()
        )
        self._saveExecutor.submit(self._doSave, roomJson, roomPath)

    def saveSynchronous(self):
        """Run save operations synchronously (used on exit to ensure data is persisted)."""
        self.saveCurrentRoomToFile()
        self.savePlayerLocationToFile()
        self.savePlayerAttributesToFile()
        self.savePlayerInventoryToFile()
        self.stats.save()
        self.tickCounter.save()
        self.saveCodexToFile()

        if self.config.showMiniMap and self.renderer.supportsImageLoading():
            if not self.isCurrentRoomSavedAsPNG():
                self.saveCurrentRoomAsPNG()
            # flush pending PNG writes so the map image update reads complete files
            future = self._saveExecutor.submit(lambda: None)
            future.result()  # block until all prior tasks are done
            self.mapImageUpdater.updateMapImage()

    def _doSave(self, roomJson, roomPath):
        """Perform save operations. Runs on a background thread.
        roomJson is a pre-built dict snapshot prepared on the main thread."""
        try:
            if roomJson is not None:
                writeJsonAtomically(roomPath, roomJson)
            self.savePlayerLocationToFile()
            self.savePlayerAttributesToFile()
            self.savePlayerInventoryToFile()
            self.stats.save()
            self.tickCounter.save()
        except Exception as e:
            _logger.error("error during save", error=str(e))
        finally:
            with self._saveLock:
                self._saveInProgress = False

        if self.config.showMiniMap and self.renderer.supportsImageLoading():
            self.mapImageUpdater.updateMapImage()

    def shutdown(self):
        """Cleanly shut down background thread pools and recreate them so the
        same WorldScreen instance can be reused when the player returns."""
        self._saveExecutor.shutdown(wait=True)
        self._saveExecutor = ThreadPoolExecutor(max_workers=1)
        self.roomPreloader.shutdown(wait=True)
        self.mapImageUpdater.shutdown(wait=True)
        self.restApiServer.shutdown()

    def _processEvents(self):
        for event in self.inputSource.pollEvents():
            if event.type == EventType.QUIT:
                self.printStatsToConsole()
                self.nextScreen = ScreenType.NONE
                self.changeScreen = True
            elif event.type == EventType.KEY_DOWN:
                self.handleKeyDownEvent(event.key)
            elif event.type == EventType.KEY_UP:
                self.handleKeyUpEvent(event.key)
            elif event.type == EventType.WINDOW_RESIZE:
                self.initializeLocationWidthAndHeight()
                self.updateConfigWindowSize()
            elif event.type == EventType.FOCUS_LOST:
                self.pausedByFocusLoss = True
            elif event.type == EventType.FOCUS_GAINED:
                self.pausedByFocusLoss = False
            elif event.type == EventType.MOUSE_DOWN:
                self.handleMouseDownEvent(event)
            elif event.type == EventType.MOUSE_UP:
                self.handleMouseUpEvent(event)
            elif event.type == EventType.MOUSE_MOTION:
                self.handleMouseMotionEvent()
            elif event.type == EventType.MOUSE_WHEEL:
                self.handleMouseWheelEvent(event)

    def _updateLivingEntities(self):
        entitiesToMoveToNewRooms = self.currentRoom.moveLivingEntities(
            self.tickCounter.getTick()
        )
        if len(entitiesToMoveToNewRooms) > 0:
            for entityToMove in entitiesToMoveToNewRooms:
                try:
                    (
                        newRoomX,
                        newRoomY,
                    ) = self.getCoordinatesForNewRoomBasedOnLivingEntityLocation(
                        entityToMove
                    )
                except Exception as e:
                    if self.config.debug:
                        _logger.debug("error moving entity to new room", error=str(e))
                    continue
                newRoom = self._loadOrGenerateRoom(
                    newRoomX, newRoomY, updateStats=False
                )

                currentLocationId = entityToMove.getLocationID()
                currentLocation = self.currentRoom.getGrid().getLocation(
                    currentLocationId
                )
                try:
                    (
                        newLocationX,
                        newLocationY,
                    ) = self.getNewLocationCoordinatesForLivingEntityBasedOnLocation(
                        currentLocation
                    )
                except Exception as e:
                    if self.config.debug:
                        _logger.debug(
                            "error getting new location for entity", error=str(e)
                        )
                    continue
                newLocation = newRoom.getGrid().getLocationByCoordinates(
                    newLocationX, newLocationY
                )

                if newLocation == -1:
                    _logger.debug(
                        "could not find new location for entity",
                        entityName=entityToMove.getName(),
                    )
                    continue

                self.currentRoom.removeEntity(entityToMove)
                self.currentRoom.removeLivingEntity(entityToMove)

                newRoom.addEntityToLocation(entityToMove, newLocation)
                newRoom.addLivingEntity(entityToMove)

                self.saveRoomToFileAsync(newRoom)

        self.currentRoom.reproduceLivingEntities(self.tickCounter.getTick())
        if self.config.npcEnabled:
            dirtyRooms = self.npcManager.tickActiveRooms(
                self.map,
                self.currentRoom.getX(),
                self.currentRoom.getY(),
                self.currentZ,
                self.config.npcSimulationRadius,
                self.tickCounter.getTick(),
            )
            for room in dirtyRooms:
                if room is not self.currentRoom:
                    self.saveRoomToFileAsync(room)

    def _updateGoals(self):
        # Re-evaluate goals; announce and persist any fresh completions.
        newlyCompleted = self.goals.evaluate()
        if not newlyCompleted:
            return
        if len(newlyCompleted) == 1:
            self.status.set("Goal complete: " + newlyCompleted[0].getDescription())
        else:
            self.status.set(str(len(newlyCompleted)) + " goals complete!")
        self.goalsJsonReaderWriter.save(self.goals.getCompletedIdentifiers())

    def _noteAchievementEvent(self, event):
        if self.achievements is not None:
            self.achievements.noteEvent(event)

    def _buildAchievementContext(self):
        return AchievementContext(
            tick=self.tickCounter.getTick(),
            dayLengthTicks=self.config.dayNightCycleLengthTicks,
            roomsExplored=self.stats.getRoomsExplored(),
            foodEaten=self.stats.getFoodEaten(),
            discovered=self.codex.getDiscoveredEntities(),
            heldClassNames=heldClassNames(self.player.getInventory()),
            depth=abs(self.currentZ),
            deepestDepth=abs(DEEPEST_Z),
            events=self.achievements.getEvents(),
        )

    def _updateAchievements(self, force=False, loaded=False):
        # Arcade achievements and leaderboards: a no-op off arcade, and
        # Achievements.update never raises, so play and saves are unaffected.
        if self.achievements is None:
            return
        self.achievements.update(
            self._buildAchievementContext,
            self.tickCounter.getTick(),
            force=force,
            loaded=loaded,
        )

    def _updateGameState(self):
        self._updateGoals()
        self._updateAchievements()
        if self.pausedByFocusLoss:
            self.draw()
            self.renderer.present()
            if self.config.limitTps:
                self.clock.tick(self.config.ticksPerSecond)
            return

        self.currentRoom.tickExcrement(self.tickCounter.getTick(), self.config)
        self.currentRoom.tickCrops(self.tickCounter.getTick(), self.config)

        if self.renderer.supportsImageLoading():
            self.handleMouseOver()

        if self.deathRespawnTicksRemaining == 0:
            self.handlePlayerActions()
        self.removeEnergyAndCheckForPlayerDeath()
        if self.config.removeDeadEntities:
            self.checkForLivingEntityDeaths()
        self._setFacingTileHint()
        self.status.checkForExpiration(self.tickCounter.getTick())
        self._publishWorldView()
        self.draw()

        self.renderer.present()
        self.tickCounter.incrementTick()

        if self.config.limitTps:
            self.clock.tick(self.config.ticksPerSecond)

        if self.deathRespawnTicksRemaining > 0:
            self.deathRespawnTicksRemaining -= 1
            if self.deathRespawnTicksRemaining == 0:
                self.respawnPlayer()

        if self.config.showMiniMap and self.renderer.supportsImageLoading():
            self.mapImageUpdater.updateIfCooldownOver()

    def run(self):
        self.restApiServer.start()
        while not self.changeScreen:
            self._processEvents()
            self._updateLivingEntities()
            self._updateGameState()

        if not os.path.exists(self.config.pathToSaveDirectory):
            os.makedirs(self.config.pathToSaveDirectory)

        self.returnCursorSlotToInventory()
        self.saveSynchronous()
        self._updateAchievements(force=True)
        self.shutdown()

        self.changeScreen = False
        return self.nextScreen
