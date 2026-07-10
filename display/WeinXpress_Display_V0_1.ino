#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <Arduino_GFX_Library.h>
#include <Adafruit_CST8XX.h>
#include <Adafruit_PCF8574.h>

#define LV_CONF_SKIP
#include <lvgl.h>

#include "BoardConfig.h"

// Display-/Touch-Transformation entsprechend dem offiziellen Board-Beispiel.
#define DISPLAY_SWAP_XY false
#define DISPLAY_MIRROR_X true
#define DISPLAY_MIRROR_Y false

static const uint32_t LCD_SPI_FREQ = 80000000;
static const uint16_t LVGL_BUF_LINES = 40;

Arduino_DataBus *bus = new Arduino_HWSPI(
  LCD_DC_PIN,
  LCD_CS_PIN,
  LCD_SCLK_PIN,
  LCD_MOSI_PIN,
  LCD_MISO_PIN,
  &SPI,
  true
);

Arduino_GFX *gfx = new Arduino_ST7796(
  bus,
  GFX_NOT_DEFINED,
  0,
  false,
  LCD_H_RES,
  LCD_V_RES
);

Adafruit_CST8XX touch;
Adafruit_PCF8574 ioExpander;

static lv_disp_draw_buf_t drawBuffer;
static lv_disp_drv_t displayDriver;
static lv_color_t pixelBuffer[LCD_H_RES * LVGL_BUF_LINES];

static lv_obj_t *statusLabel = nullptr;

static uint8_t displayRotationFromConfig() {
  const bool gfxMirrorX = !DISPLAY_MIRROR_X;
  const bool gfxMirrorY = DISPLAY_MIRROR_Y;

  if (!DISPLAY_SWAP_XY && !gfxMirrorX && !gfxMirrorY) return 0;
  if ( DISPLAY_SWAP_XY &&  gfxMirrorX && !gfxMirrorY) return 1;
  if (!DISPLAY_SWAP_XY &&  gfxMirrorX &&  gfxMirrorY) return 2;
  if ( DISPLAY_SWAP_XY && !gfxMirrorX &&  gfxMirrorY) return 3;
  if (!DISPLAY_SWAP_XY &&  gfxMirrorX && !gfxMirrorY) return 4;
  if ( DISPLAY_SWAP_XY &&  gfxMirrorX &&  gfxMirrorY) return 5;
  if (!DISPLAY_SWAP_XY && !gfxMirrorX &&  gfxMirrorY) return 6;

  return 7;
}

static void setExpanderPin(uint8_t pin, bool level) {
  static uint8_t outputState = 0xFF;

  if (level) {
    outputState |= (1U << pin);
  } else {
    outputState &= ~(1U << pin);
  }

  ioExpander.digitalWriteByte(outputState);
}

static void resetDisplay() {
  if (!ioExpander.begin(PCF8574_ADDR, &Wire)) {
    Serial.println("FEHLER: PCF8574 nicht gefunden");
    return;
  }

  ioExpander.digitalWriteByte(0xFF);
  delay(20);

  setExpanderPin(PCF8574_PIN_LCD_RST, false);
  delay(120);

  setExpanderPin(PCF8574_PIN_LCD_RST, true);
  delay(120);
}

static void flushDisplay(
  lv_disp_drv_t *driver,
  const lv_area_t *area,
  lv_color_t *colorData
) {
  const uint32_t width = area->x2 - area->x1 + 1;
  const uint32_t height = area->y2 - area->y1 + 1;

#if (LV_COLOR_16_SWAP != 0)
  gfx->draw16bitBeRGBBitmap(
    area->x1,
    area->y1,
    reinterpret_cast<uint16_t *>(&colorData->full),
    width,
    height
  );
#else
  gfx->draw16bitRGBBitmap(
    area->x1,
    area->y1,
    reinterpret_cast<uint16_t *>(&colorData->full),
    width,
    height
  );
#endif

  lv_disp_flush_ready(driver);
}

static void readTouch(
  lv_indev_drv_t *,
  lv_indev_data_t *data
) {
  static int16_t lastX = 0;
  static int16_t lastY = 0;

  if (touch.touched()) {
    const CST_TS_Point point = touch.getPoint();

    lastX = constrain(point.x, 0, static_cast<int16_t>(gfx->width() - 1));
    lastY = constrain(point.y, 0, static_cast<int16_t>(gfx->height() - 1));

    data->state = LV_INDEV_STATE_PR;
  } else {
    data->state = LV_INDEV_STATE_REL;
  }

  data->point.x = lastX;
  data->point.y = lastY;
}

static void initializeLvgl() {
  lv_init();

  lv_disp_draw_buf_init(
    &drawBuffer,
    pixelBuffer,
    nullptr,
    LCD_H_RES * LVGL_BUF_LINES
  );

  lv_disp_drv_init(&displayDriver);
  displayDriver.hor_res = gfx->width();
  displayDriver.ver_res = gfx->height();
  displayDriver.flush_cb = flushDisplay;
  displayDriver.draw_buf = &drawBuffer;
  lv_disp_drv_register(&displayDriver);

  static lv_indev_drv_t touchDriver;
  lv_indev_drv_init(&touchDriver);
  touchDriver.type = LV_INDEV_TYPE_POINTER;
  touchDriver.read_cb = readTouch;
  lv_indev_drv_register(&touchDriver);
}

static void setStatus(const char *text) {
  if (statusLabel != nullptr) {
    lv_label_set_text(statusLabel, text);
  }
}

static void buttonClicked(lv_event_t *event) {
  const intptr_t buttonNumber =
    reinterpret_cast<intptr_t>(lv_event_get_user_data(event));

  if (buttonNumber == 1) {
    setStatus("Fach 1 gedrueckt");
    Serial.println("FACH:1");
  } else if (buttonNumber == 2) {
    setStatus("Fach 2 gedrueckt");
    Serial.println("FACH:2");
  }
}

static lv_obj_t *createButton(
  lv_obj_t *parent,
  const char *caption,
  lv_coord_t yPosition,
  intptr_t buttonNumber
) {
  lv_obj_t *button = lv_btn_create(parent);

  lv_obj_set_size(button, 260, 95);
  lv_obj_align(button, LV_ALIGN_TOP_MID, 0, yPosition);

  lv_obj_set_style_bg_color(
    button,
    lv_color_hex(0x1F5FFF),
    LV_PART_MAIN
  );

  lv_obj_set_style_bg_color(
    button,
    lv_color_hex(0x163FA8),
    LV_PART_MAIN | LV_STATE_PRESSED
  );

  lv_obj_set_style_radius(button, 18, LV_PART_MAIN);
  lv_obj_set_style_shadow_width(button, 12, LV_PART_MAIN);
  lv_obj_set_style_shadow_opa(button, LV_OPA_30, LV_PART_MAIN);

  lv_obj_add_event_cb(
    button,
    buttonClicked,
    LV_EVENT_CLICKED,
    reinterpret_cast<void *>(buttonNumber)
  );

  lv_obj_t *label = lv_label_create(button);
  lv_label_set_text(label, caption);
  lv_obj_set_style_text_color(
    label,
    lv_color_hex(0xFFFFFF),
    LV_PART_MAIN
  );
  lv_obj_center(label);

  return button;
}

static void createUserInterface() {
  lv_obj_t *screen = lv_scr_act();

  lv_obj_set_style_bg_color(
    screen,
    lv_color_hex(0x07111F),
    LV_PART_MAIN
  );

  lv_obj_set_style_bg_opa(
    screen,
    LV_OPA_COVER,
    LV_PART_MAIN
  );

  lv_obj_t *title = lv_label_create(screen);
  lv_label_set_text(title, "WeinXpress");
  lv_obj_set_style_text_color(
    title,
    lv_color_hex(0xFFFFFF),
    LV_PART_MAIN
  );
  lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 38);

  lv_obj_t *subtitle = lv_label_create(screen);
  lv_label_set_text(subtitle, "Display-Test V0.1");
  lv_obj_set_style_text_color(
    subtitle,
    lv_color_hex(0x9FB0CA),
    LV_PART_MAIN
  );
  lv_obj_align(subtitle, LV_ALIGN_TOP_MID, 0, 70);

  createButton(screen, "Fach 1", 125, 1);
  createButton(screen, "Fach 2", 255, 2);

  statusLabel = lv_label_create(screen);
  lv_label_set_text(statusLabel, "Status: Bereit");
  lv_obj_set_style_text_color(
    statusLabel,
    lv_color_hex(0xAFC4E6),
    LV_PART_MAIN
  );
  lv_obj_align(statusLabel, LV_ALIGN_BOTTOM_MID, 0, -35);
}

static void initializeBoard() {
  Serial.begin(115200);
  delay(500);

  Serial.println();
  Serial.println("WeinXpress Display V0.1 startet");

  Wire.begin(
    NEXTION_IIC_SDA_PIN,
    NEXTION_IIC_SCL_PIN,
    400000
  );

  resetDisplay();

  gfx->begin(LCD_SPI_FREQ);
  gfx->setRotation(displayRotationFromConfig());
  gfx->fillScreen(RGB565_BLACK);

  pinMode(LCD_BL_PIN, OUTPUT);
  digitalWrite(LCD_BL_PIN, HIGH);

  if (!touch.begin(&Wire, CST826_ADDR)) {
    Serial.println("WARNUNG: CST826 Touch nicht gefunden");
  }

  initializeLvgl();
}

void setup() {
  initializeBoard();
  createUserInterface();
}

void loop() {
  static uint32_t lastMillis = millis();

  const uint32_t currentMillis = millis();
  lv_tick_inc(currentMillis - lastMillis);
  lastMillis = currentMillis;

  lv_timer_handler();
  delay(5);
}
